import os

# Disable ONNX Runtime & ChromaDB telemetry before any third-party module imports.
os.environ.setdefault("ORT_DISABLE_TELEMETRY", "1")
os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")
