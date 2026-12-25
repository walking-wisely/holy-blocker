MODEL_ID = "Freepik/nsfw_image_detector"
REVISION = "15b85477e4fd2000db76ae9aae0f89a72f95e2e3"
FILES = {
    "config.json": "39f53e86cc4868e0e11396b523c906f376621f54c1025ffc9ee2ee840542a41b",
    "model.safetensors": "024a9d4818fae2656403bf626c9f8c9e7789c2da274749fbebb1060d8fdaa7ab",
}

ARCHITECTURE = "eva02_base_patch14_448"
LABELS = ("neutral", "low", "medium", "high")
WEIGHT_PREFIX = "timm_model."
INPUT_SHAPE = (1, 3, 448, 448)
# config.json of the pinned revision, pretrained_cfg.mean and .std
MEAN = (0.48145466, 0.4578275, 0.40821073)
STD = (0.26862954, 0.26130258, 0.27577711)

# "fused" keeps timm's scaled_dot_product_attention; "decomposed" spells it out as matmul + softmax.
VARIANTS = {
    f"{precision}-{attention}": (precision, attention)
    for attention in ("fused", "decomposed")
    for precision in ("fp32", "fp16")
}
# See ane_attention.py.
VARIANTS["fp16-ane"] = ("fp16", "ane")
COMPUTE_UNITS = {"CPU_AND_GPU": "gpu", "CPU_AND_NE": "ne"}
