"""Write the compiled_fixturepkg wheel, see README.md."""

import base64
import hashlib
import pathlib
import zipfile

NAME = "compiled_fixturepkg"
VERSION = "1.0.0"
DIST_INFO = f"{NAME}-{VERSION}.dist-info"
PLACEHOLDER = "Placeholder for a compiled module, not a real library.\n"

FILES = {
    f"{NAME}.abi3.so": PLACEHOLDER,
    f"{NAME}.cp310-win_amd64.pyd": PLACEHOLDER,
    f"{DIST_INFO}/METADATA": (
        "Metadata-Version: 2.1\n"
        f"Name: {NAME}\n"
        f"Version: {VERSION}\n"
        "Summary: Placeholder compiled module for testing rope\n"
    ),
    f"{DIST_INFO}/WHEEL": (
        "Wheel-Version: 1.0\n"
        "Generator: build_wheel.py\n"
        "Root-Is-Purelib: true\n"
        "Tag: py3-none-any\n"
    ),
}


def record_line(name: str, content: str) -> str:
    data = content.encode()
    digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest())
    return f"{name},sha256={digest.rstrip(b'=').decode()},{len(data)}\n"


def main() -> None:
    record = f"{DIST_INFO}/RECORD"
    lines = [record_line(name, content) for name, content in FILES.items()]
    files = {**FILES, record: "".join(lines) + f"{record},,\n"}

    dist = pathlib.Path(__file__).parent / "dist"
    dist.mkdir(exist_ok=True)
    wheel = dist / f"{NAME}-{VERSION}-py3-none-any.whl"
    with zipfile.ZipFile(wheel, "w") as archive:
        for name, content in files.items():
            info = zipfile.ZipInfo(name, date_time=(2016, 1, 1, 0, 0, 0))
            info.external_attr = 0o644 << 16
            archive.writestr(info, content)


if __name__ == "__main__":
    main()
