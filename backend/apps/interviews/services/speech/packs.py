"""Voice packs: pinned files with their sizes and SHA-256, downloaded once per language.

Licences are recorded in packaging/THIRD_PARTY_SPEECH.txt; changing a file here means updating that too.
"""
from __future__ import annotations

# id -> (label, folder, [(relative path, url, bytes, sha256)])
PACKS = {
    "voice-en-in": ("Interviewer voice: Indian English", "indian-english", [
        ("config.json",
         "https://huggingface.co/sulabhkatiyar/indic-tiny-tts-english/resolve/c2b1dd7607a2198483a7373a4d861e6663cc1c7c/config.json",
         3092, "73cfcb310c4074b35a8315050d366fbc169ecefb85be3bcfae9901b09298e1f9"),
        ("onnx/text_encoder.onnx",
         "https://huggingface.co/sulabhkatiyar/indic-tiny-tts-english/resolve/c2b1dd7607a2198483a7373a4d861e6663cc1c7c/onnx/text_encoder.onnx",
         17692766, "e2e6f4cac08a0b4f8a39e4306df42066930b90fbce27a70453aaa68f91c74873"),
        ("onnx/flow_decoder.onnx",
         "https://huggingface.co/sulabhkatiyar/indic-tiny-tts-english/resolve/c2b1dd7607a2198483a7373a4d861e6663cc1c7c/onnx/flow_decoder.onnx",
         19169253, "5b6a911751f8dfd8e01feb05ae281c4bfde7cb6df2e90ae7870b3685dc582d05"),
        ("onnx/vocoder.onnx",
         "https://huggingface.co/sulabhkatiyar/indic-tiny-tts-english/resolve/c2b1dd7607a2198483a7373a4d861e6663cc1c7c/onnx/vocoder.onnx",
         54150036, "44d36238a761750447038895ab194e2378f6f4ba2c2d089a4766fa52810ef353"),
        ("LICENSE.md",
         "https://huggingface.co/sulabhkatiyar/indic-tiny-tts-english/resolve/c2b1dd7607a2198483a7373a4d861e6663cc1c7c/LICENSE.md",
         5270, "511ef4ee744fccfe21ed56c00d35870180638574fc313d4ad2db09ce7271a902"),
    ]),
    "voice-en-hi": ("Interviewer voice: English and Hindi", "supertonic", [
        ("onnx/duration_predictor.onnx",
         "https://huggingface.co/Supertone/supertonic-3/resolve/3cadd1ee6394adea1bd021217a0e650ede09a323/onnx/duration_predictor.onnx",
         3700147, "c3eb91414d5ff8a7a239b7fe9e34e7e2bf8a8140d8375ffb14718b1c639325db"),
        ("onnx/text_encoder.onnx",
         "https://huggingface.co/Supertone/supertonic-3/resolve/3cadd1ee6394adea1bd021217a0e650ede09a323/onnx/text_encoder.onnx",
         36416150, "c7befd5ea8c3119769e8a6c1486c4edc6a3bc8365c67621c881bbb774b9902ff"),
        ("onnx/vector_estimator.onnx",
         "https://huggingface.co/Supertone/supertonic-3/resolve/3cadd1ee6394adea1bd021217a0e650ede09a323/onnx/vector_estimator.onnx",
         256534781, "883ac868ea0275ef0e991524dc64f16b3c0376efd7c320af6b53f5b780d7c61c"),
        ("onnx/vocoder.onnx",
         "https://huggingface.co/Supertone/supertonic-3/resolve/3cadd1ee6394adea1bd021217a0e650ede09a323/onnx/vocoder.onnx",
         101424195, "085de76dd8e8d5836d6ca66826601f615939218f90e519f70ee8a36ed2a4c4ba"),
        ("onnx/tts.json",
         "https://huggingface.co/Supertone/supertonic-3/resolve/3cadd1ee6394adea1bd021217a0e650ede09a323/onnx/tts.json",
         8253, "42078d3aef1cd43ab43021f3c54f47d2d75ceb4e75f627f118890128b06a0d09"),
        ("onnx/unicode_indexer.json",
         "https://huggingface.co/Supertone/supertonic-3/resolve/3cadd1ee6394adea1bd021217a0e650ede09a323/onnx/unicode_indexer.json",
         277676, "9bf7346e43883a81f8645c81224f786d43c5b57f3641f6e7671a7d6c493cb24f"),
        ("voice_styles/F1.json",
         "https://huggingface.co/Supertone/supertonic-3/resolve/3cadd1ee6394adea1bd021217a0e650ede09a323/voice_styles/F1.json",
         292046, "bbdec6ee00231c2c742ad05483df5334cab3b52fda3ba38e6a07059c4563dbc2"),
        ("voice_styles/M1.json",
         "https://huggingface.co/Supertone/supertonic-3/resolve/3cadd1ee6394adea1bd021217a0e650ede09a323/voice_styles/M1.json",
         291748, "e35604687f5d23694b8e91593a93eec0e4eca6c0b02bb8ed69139ab2ea6b0a5b"),
        ("LICENSE",
         "https://huggingface.co/Supertone/supertonic-3/resolve/3cadd1ee6394adea1bd021217a0e650ede09a323/LICENSE",
         15007, "0d944a9110fed9a9602d60e0423a272903e7bd21ab060490774efc77c2275e9f"),
    ]),
    "voice-te": ("Interviewer voice: Telugu", "piper-te", [
        ("te_IN-padmavathi-medium.onnx",
         "https://huggingface.co/rhasspy/piper-voices/resolve/97f2183611472245675bc257b5849a85ad0e853e/te/te_IN/padmavathi/medium/te_IN-padmavathi-medium.onnx",
         63516050, "414aa5960d91ceb6e45bbdf8c27fdc71af09f205130d7be4e99470f3c2cfa57d"),
        ("te_IN-padmavathi-medium.onnx.json",
         "https://huggingface.co/rhasspy/piper-voices/resolve/97f2183611472245675bc257b5849a85ad0e853e/te/te_IN/padmavathi/medium/te_IN-padmavathi-medium.onnx.json",
         4974, "6c86e4ee99d379815f78a75f23cdad62ccf50370062dd915c233d6e22de7109f"),
        ("te_IN-venkatesh-medium.onnx",
         "https://huggingface.co/rhasspy/piper-voices/resolve/97f2183611472245675bc257b5849a85ad0e853e/te/te_IN/venkatesh/medium/te_IN-venkatesh-medium.onnx",
         63516050, "dfaa5b7833cd48d946f3fe18c9c934aaa4e8590aac6922fddf34783a694c3c87"),
        ("te_IN-venkatesh-medium.onnx.json",
         "https://huggingface.co/rhasspy/piper-voices/resolve/97f2183611472245675bc257b5849a85ad0e853e/te/te_IN/venkatesh/medium/te_IN-venkatesh-medium.onnx.json",
         4973, "59bad556763d1f24b3434201d7bdee275bb1a70db3e1c65d38e6c3d39b224343"),
    ]),
    "listen-hi": ("Speech recognition: Hindi", "stt-hi", [
        ("model.int8.onnx",
         "https://huggingface.co/OpenVoiceOS-Model-Exports/ai4bharat-indicconformer-hi-onnx/resolve/8960b8611af5b8c375d442d52907360176410c8b/model.int8.onnx",
         137677313, "c2044177b6d44494fe40be755466845a4c7bd1b5a5d1f6a15b33b2b4ba6011cd"),
        ("vocab.txt",
         "https://huggingface.co/OpenVoiceOS-Model-Exports/ai4bharat-indicconformer-hi-onnx/resolve/8960b8611af5b8c375d442d52907360176410c8b/vocab.txt",
         2700, "152e58dc9469feb8f74fb006245616ad7cd91b3f7a5ace72ec53f970db10c981"),
    ]),
    "listen-te": ("Speech recognition: Telugu", "stt-te", [
        ("model.int8.onnx",
         "https://huggingface.co/OpenVoiceOS-Model-Exports/ai4bharat-indicconformer-te-onnx/resolve/d952dec2a1d256a1569cdfc9a9615cba05a1a2e3/model.int8.onnx",
         137677313, "d615acecbfcffca3fa04ed8bc62284ba30cf48f90f537d4d0040b1b0e75f0b1c"),
        ("vocab.txt",
         "https://huggingface.co/OpenVoiceOS-Model-Exports/ai4bharat-indicconformer-te-onnx/resolve/d952dec2a1d256a1569cdfc9a9615cba05a1a2e3/vocab.txt",
         2706, "dc0b7bbb9eca8d3c8aebf1eb86e3144c90d692b4008cf5a32d46437b942b23ac"),
    ]),
}

# What a language needs. English recognition is the Whisper model inside the installer.
LANGUAGE_PACKS = {"en": ["voice-en-in"], "hi": ["voice-en-hi", "listen-hi"], "te": ["voice-te", "listen-te"]}
