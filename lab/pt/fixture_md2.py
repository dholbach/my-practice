import nh3

from my_practice.templatetags.markdown_filters import render_markdown

print("nh3", nh3.__version__ if hasattr(nh3, "__version__") else "?")
variants = {
    "tab": "java\tscript:alert(1)",
    "newline": "java\nscript:alert(1)",
    "cr": "java\rscript:alert(1)",
    "entity tab": "java&#9;script:alert(1)",
    "entity Tab": "java&Tab;script:alert(1)",
    "entity newline": "java&NewLine;script:alert(1)",
    "leading ctrl": "\x01javascript:alert(1)",
    "leading space": " javascript:alert(1)",
    "colon entity": "javascript&colon;alert(1)",
}
for name, url in variants.items():
    out = str(render_markdown(f'<a href="{url}">x</a>'))
    print(f"{name:15} -> {out.strip()!r}")
