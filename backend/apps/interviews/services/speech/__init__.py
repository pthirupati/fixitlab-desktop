"""On-device neural speech for the desktop app: interviewer voices and Hindi/Telugu recognition.

The models are not in the installer. Each language downloads its files once, from a pinned
revision, and every file is checked against its SHA-256 (see packs.py). Everything then runs
on this computer with ONNX Runtime; no audio or text leaves it.
"""
