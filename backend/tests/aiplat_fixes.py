"""Reference command sequences for the AI platform labs (``aip-*``)."""

ENV = "/etc/app/gateway.env"
SOURCE = "source /etc/app/gateway.env"  # on its own line: the lab shell expands a whole line before it runs it
CALL = ("curl -s localhost:4000/v1/chat/completions -H \"Authorization: Bearer $GATEWAY_KEY\""
        " -d '{\"model\":\"support-chat\"}'")

FIXES = {
    "aip-lora-promote": [
        "aiplat run show lora-night",
        "aiplat dataset validate support",
        "sed -i 's/reset steps\\.\"$/reset steps.\"}/' /data/datasets/support.jsonl",
        "sed -i 's/\"answer\":/\"completion\":/' /data/datasets/support.jsonl",
        "aiplat tokenize support --max-length 1024",
        "aiplat train lora --data support --name support-v1 --gpu 4 --batch-size 8",
        "aiplat eval support-v1",
        "aiplat model register --run support-v1 --name support-assistant",
        "aiplat model promote support-assistant 1 --stage production",
    ],
    "aip-gateway-limits": [
        SOURCE,
        CALL,
        "aiplat gateway log",
        "aiplat gateway route set support-chat --backend chat --fallback chat-small",
        "echo \"GATEWAY_KEY=$(aiplat gateway key create support-app --rpm 120 -q)\" > /etc/app/gateway.env",
        "echo \"GATEWAY_KEY=$(aiplat gateway key create nightly-batch --rpm 20 -q)\" > /etc/batch/gateway.env",
        "aiplat gateway key revoke shared",
        SOURCE,
        CALL,
    ],
    "aip-autoscale": [
        "aiplat load chat --rps 12 --seconds 120",
        "aiplat deploy autoscale chat --min 1 --max 4 --target-queue 10",
        "aiplat load chat --rps 12 --seconds 180",
        "aiplat load chat --rps 2 --seconds 300",
    ],
}
