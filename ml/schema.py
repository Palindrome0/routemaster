FEATURE_KEYS = (
    "dist_left_km",
    "current_delay_min",
    "fog_count",
    "min_vis_m",
    "staleness_min",
    "hour_ist",
    "is_live",
)
TARGET_COL = "extra_delay_min"
MODEL_PATH = "models/fog_delay_model.joblib"
METRICS_PATH = "models/fog_delay_metrics.json"
REAL_DATA_PATH = "data/ml/delay_training.csv"
SYNTH_DATA_PATH = "data/ml/delay_training_synthetic.csv"
