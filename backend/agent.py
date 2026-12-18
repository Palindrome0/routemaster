import json
import os
import re
import requests
from dotenv import load_dotenv

try:
    from .trip_engine import evaluate_journey, parse_voice_with_alternatives
    from .delay_model import predict_delay_distribution
    from .rag_engine import retrieve_policy
except ImportError:
    from trip_engine import evaluate_journey, parse_voice_with_alternatives
    from delay_model import predict_delay_distribution
    from rag_engine import retrieve_policy

load_dotenv(".env")

_POLICY_KEYWORDS = {
    "tte", "extension", "extend", "stay", "onboard", "tatkal", "tq", "waitlist",
    "refund", "tdr", "pnr", "linked", "rule", "rules", "sop", "policy", "caution",
    "speed", "limit", "bail", "exit", "bus", "taxi", "platform", "buffer", "fog",
    "visibility", "missed", "miss", "counter", "uts", "railone", "chart", "ticket",
}
_DELAY_KEYWORDS = {"fog", "delay", "late", "sigma", "risk", "visibility", "dense", "moderate"}


def _detect_intents(text, context):
    low = (text or "").lower()
    words = set(re.findall(r"[a-z0-9]+", low))
    parsed = parse_voice_with_alternatives(text, context.get("alternatives"))
    has_journey = bool(parsed.get("leg1_train") or context.get("leg1_train"))
    wants_journey = has_journey and bool(
        parsed.get("leg1_train")
        or any(k in low for k in ("catch", "miss", "make", "connect", "status", "eta", "route", "check"))
    )
    wants_policy = bool(words & _POLICY_KEYWORDS)
    wants_delay_check = bool(words & _DELAY_KEYWORDS) and not wants_journey and bool(context.get("station_code") or parsed.get("junction"))
    if not (wants_journey or wants_policy or wants_delay_check):
        wants_policy = True
    return {
        "parsed": parsed,
        "wants_journey": wants_journey,
        "wants_policy": wants_policy,
        "wants_delay_check": wants_delay_check,
    }


def _synthesize_with_gemini(query, tool_outputs):
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        return None
    prompt = (
        "You are RouteMaster FogChain Copilot. Answer concisely using ONLY the JSON tool outputs below. "
        "Cite policy sections by name when used. Never invent train times, delays, or rules."


        f"User query: {query}"

        f"Tool outputs: {json.dumps(tool_outputs, default=str)[:6000]}"
    )
    try:
        r = requests.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash-lite:generateContent?key={key}",
            json={"contents": [{"parts": [{"text": prompt}]}]},
            timeout=12,
        )
        r.raise_for_status()
        data = r.json()
        return data["candidates"][0]["content"]["parts"][0]["text"].strip()
    except Exception:
        return None


def _synthesize_grounded(tool_outputs):
    parts = []
    citations = []
    j = tool_outputs.get("journey")
    if j:
        parts.append(f"{j['headline']} {j['summary']}")
        tr = j.get("transfer")
        if tr and tr.get("catch_prob_pct") is not None:
            parts.append(
                f"Transfer margin: {tr['rail_margin_min']} min "
                f"(catch probability ~{tr['catch_prob_pct']}%)."
            )
    d = tool_outputs.get("delay_prediction")
    if d:
        parts.append(
            f"FogChain delay estimate: +{round(d.get('predicted_delay_min') or 0)} min "
            f"({d.get('risk_level', 'LOW')} risk, extra +{round(d.get('extra_delay_min') or 0)} min on live ETA)."
        )
    policies = tool_outputs.get("policies") or []
    if policies:
        top = policies[0]
        parts.append(f"Policy ({top['section']}): {top['text']}")
        citations = [{"section": p["section"], "source": p["source"], "score": p["score"]} for p in policies]
    if not parts:
        return "I couldn't find a matching train or policy rule. Try including a 5-digit train number or asking about TTE, Tatkal, TDR refunds, or fog rules.", citations
    return "\n\n".join(parts), citations


def run_agent(query, context=None):
    ctx = context or {}
    text = (query or "").strip()
    intents = _detect_intents(text, ctx)
    parsed = intents["parsed"]

    tools_used = []
    tool_outputs = {}

    if intents["wants_journey"]:
        leg1 = parsed.get("leg1_train") or ctx.get("leg1_train")
        j_code = parsed.get("junction") or ctx.get("junction")
        d_code = parsed.get("destination") or ctx.get("destination")
        leg2 = parsed.get("leg2_train") or ctx.get("leg2_train")
        leg1_date = parsed.get("leg1_date") or ctx.get("leg1_date")
        if leg1 and j_code and d_code:
            try:
                res = evaluate_journey(
                    leg1_train=leg1,
                    junction=j_code,
                    destination=d_code,
                    leg2_train=leg2,
                    user_lat=ctx.get("user_lat"),
                    user_lng=ctx.get("user_lng"),
                    leg1_date=leg1_date,
                )
                tool_outputs["journey"] = res
                tools_used.append("evaluate_journey")
            except Exception as e:
                tool_outputs["journey_error"] = str(e)

    if intents["wants_delay_check"]:
        feats = {
            "train_number": parsed.get("leg1_train") or ctx.get("leg1_train"),
            "station_code": parsed.get("junction") or ctx.get("station_code") or ctx.get("junction"),
            "current_delay_min": float(ctx.get("current_delay_min") or 0.0),
            "dist_left_km": ctx.get("dist_left_km"),
            "fog_count": int(ctx.get("fog_count") or (1 if "fog" in text.lower() else 0)),
            "min_vis_m": ctx.get("min_vis_m", 180 if "dense fog" in text.lower() else (600 if "fog" in text.lower() else 4000)),
            "humidity": ctx.get("humidity", 95 if "fog" in text.lower() else 55),
            "is_live": bool(ctx.get("is_live", True)),
        }
        tool_outputs["delay_prediction"] = predict_delay_distribution(feats)
        tools_used.append("predict_delay_distribution")

    if intents["wants_policy"]:
        policies = retrieve_policy(text, top_k=3)
        if policies:
            tool_outputs["policies"] = policies
            tools_used.append("retrieve_policy")

    llm_answer = _synthesize_with_gemini(text, tool_outputs)
    grounded_answer, citations = _synthesize_grounded(tool_outputs)
    if llm_answer:
        answer = llm_answer
        orchestrator = "gemini-2.5-flash-lite"
    else:
        answer = grounded_answer
        orchestrator = "deterministic-router"

    return {
        "query": text,
        "orchestrator": orchestrator,
        "tools_used": tools_used,
        "parsed": parsed,
        "answer": answer,
        "citations": citations,
        "journey": tool_outputs.get("journey"),
        "journey_error": tool_outputs.get("journey_error"),
        "delay_prediction": tool_outputs.get("delay_prediction"),
    }
