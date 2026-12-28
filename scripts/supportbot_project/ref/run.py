"""Try the assistant: prints what the pipeline does for a few real questions."""
try:
    import projectfiles
    from supportbot import app
except ModuleNotFoundError:
    raise SystemExit("The Run button cannot load a multi-file project here. Press Check Solution: it runs the whole project.")


def main():
    assistant = app.Assistant(projectfiles.FILES)
    for audience, question in [
        ("public", "How many days do I have to request a refund?"),
        ("public", "How do I reset my password?"),
        ("public", "Who is on call for the orders API?"),
        ("staff", "Who is on call for the orders API?"),
        ("public", "Do you sell pizza?"),
    ]:
        result = assistant.answer(question, audience)
        print(f"[{audience}] {question}\n  -> {result['answer']}  sources={result['sources']}")


if __name__ == "__main__":
    main()
