"""Prepare the two HTML pages and the NGINX template during the image build."""
from base64 import b64encode
from hashlib import sha256
from pathlib import Path
import re


def build(path):
    # The architecture page also works as one offline file. Allow exactly
    # its two inline scripts and stylesheet on this one URL, with no unsafe-inline.
    page = (path / "architecture.html").read_text()

    def hashes(tag):
        blocks = re.findall(rf"<{tag}\b[^>]*>(.*?)</{tag}>", page, re.S)
        if not blocks:
            raise ValueError(f"No {tag} in architecture page")
        return " ".join("'sha256-" + b64encode(sha256(body.encode()).digest()).decode() + "'"
                        for body in blocks)

    config = (path / "nginx.conf").read_text()
    for tag in ("script", "style"):
        config = config.replace(f"@{tag}-hashes@", hashes(tag))
    (path / "default.conf.template").write_text(config)

    # Reuse cached assets on reload, but switch URLs when the contents change.
    index = (path / "index.html").read_text()
    for name in ("app.js", "styles.css"):
        version = sha256((path / name).read_bytes()).hexdigest()[:12]
        index = index.replace(f'"/{name}"', f'"/{name}?v={version}"')
    (path / "index.html").write_text(index)


if __name__ == "__main__":
    build(Path(__file__).parent)
