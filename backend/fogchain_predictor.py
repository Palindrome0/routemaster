import json
import math
from pathlib import Path
from typing import Any
import numpy as np
import xgboost as xgb

MODEL_PATH=Path("data/ml/models/fogchain_xgb_india_v1.json")
LOOKUP_PATH=Path("data/ml/models/fogchain_india_v1.lookup.json")

class FogChainPredictor:
    def __init__(self,model_path:Path=MODEL_PATH,lookup_path:Path=LOOKUP_PATH):
        self.booster=xgb.Booster()
        self.booster.load_model(str(model_path))
        with open(lookup_path) as f:
            data=json.load(f)
        self.features=data["features"]
        self.cat_map=data["category_map"]
        self.global_med=float(data["global_median"])
        self.st_med=data["station_median"]
        self.tr_med=data["train_median"]
        self.tr_p90=data["train_p90"]

    def predict_stop(
        self,
        train_number:str,
        station_code:str,
        seq:int=1,
        category:str="UNK",
        sched_hour:float=12.0,
        sched_dow:int=0,
        prev_delay:float|None=None,
        visibility_m:float|None=None,
        humidity:float|None=None,
        temperature:float|None=None,
        wind_speed:float|None=None,
    )->dict[str,Any]:
        tn=str(train_number).strip().lstrip("0")
        sc=str(station_code).strip().upper()
        st_m=float(self.st_med.get(sc,self.global_med))
        tr_m=float(self.tr_med.get(tn,st_m))
        tr_p90=float(self.tr_p90.get(tn,st_m*2.0))
        cat_id=float(self.cat_map.get(str(category).strip().upper(),self.cat_map.get("UNK",0)))
        has_lag=1.0 if prev_delay is not None else 0.0
        vis_val=float(visibility_m) if visibility_m is not None else float("nan")
        log_vis=math.log1p(max(0.0,vis_val)) if not math.isnan(vis_val) else float("nan")
        is_fog=float(1 if vis_val<1000 else 0) if not math.isnan(vis_val) else float("nan")
        row=np.array([[
            cat_id,float(seq),float(sched_hour),float(sched_dow),
            st_m,tr_m,tr_p90,
            float(prev_delay) if has_lag else float("nan"),has_lag,
            log_vis,is_fog,
            float(humidity) if humidity is not None else float("nan"),
            float(temperature) if temperature is not None else float("nan"),
            float(wind_speed) if wind_speed is not None else float("nan"),
        ]],dtype=np.float32)
        dmat=xgb.DMatrix(row,feature_names=self.features)
        pred=max(-30.0,float(self.booster.predict(dmat)[0]))
        if pred<15:
            risk="LOW"
        elif pred<45:
            risk="MODERATE"
        elif pred<90:
            risk="HIGH"
        else:
            risk="SEVERE"
        return {
            "train_number":tn,
            "station_code":sc,
            "predicted_delay_min":round(pred,1),
            "historical_median_min":round(tr_m,1),
            "historical_p90_min":round(tr_p90,1),
            "risk_level":risk,
            "used_live_lag":bool(has_lag),
            "used_weather":not math.isnan(vis_val),
        }

    def rank_trains(self,candidates:list[dict[str,Any]])->list[dict[str,Any]]:
        scored=[]
        for c in candidates:
            res=self.predict_stop(**c)
            ride=float(c.get("ride_duration_min",0.0)) if "ride_duration_min" in c else None
            score=res["predicted_delay_min"]+0.15*res["historical_p90_min"]
            res["reliability_score"]=round(score,2)
            if ride is not None:
                res["expected_total_min"]=round(ride+max(0.0,res["predicted_delay_min"]),1)
            scored.append(res)
        return sorted(scored,key=lambda x:x.get("expected_total_min",x["reliability_score"]))
