from my_practice.templatetags.markdown_filters import render_markdown

corpus = [
    "[x](javascript:alert(1))",
    "[x](JaVaScRiPt:alert(1))",
    "[x](java\tscript:alert(1))",
    "[x](data:text/html;base64,PHNjcmlwdD4=)",
    "[x](vbscript:msgbox(1))",
    "<img src=x onerror=alert(1)>",
    "<svg onload=alert(1)>",
    "<iframe src=//evil></iframe>",
    '<a href="javascript:alert(1)" onclick="alert(2)">x</a>',
    "<a href='//evil' target=_blank>x</a>",
    "<style>@import 'x';</style>",
    "<script>alert(1)</script>",
    "<math><mi xlink:href=javascript:alert(1)>x</mi></math>",
    "![img](javascript:alert(1))",
    "<details open ontoggle=alert(1)>",
    "<form action=//evil><input name=x></form>",
    "<meta http-equiv=refresh content='0;url=//evil'>",
]
bad = 0
for c in corpus:
    out = str(render_markdown(c))
    low = out.lower()
    danger = any(
        t in low
        for t in (
            "javascript:",
            "onerror",
            "onload",
            "onclick",
            "ontoggle",
            "<script",
            "<iframe",
            "<svg",
            "<img",
            "<style",
            "<form",
            "<meta",
            "data:text",
            "vbscript:",
            "<math",
        )
    )
    bad += danger
    print(
        ("DANGER " if danger else "ok     "),
        repr(c)[:60],
        "->",
        out.strip()[:90].replace("\n", " "),
    )
print("dangerous outputs:", bad)
