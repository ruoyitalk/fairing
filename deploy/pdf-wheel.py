"""Supply the pinned Linux wheel separately from the immutable Git archive."""
import hashlib
import sys
from urllib.request import urlopen

WHEEL = "pypdfium2-5.16.1-py3-none-manylinux_2_17_x86_64.manylinux2014_x86_64.whl"
SHA = "d0267f03985910f8e43e7b59047a8e89a26c64d842c7f30e3328f560edcb2f98"
URL = "https://files.pythonhosted.org/packages/b9/53/cd274fdf1992f05bfd748f9b59748857367bb7782f4105ad18d867464b0d/" + WHEEL


def verified(stream):
    data = stream.read(5_000_000)
    if hashlib.sha256(data).hexdigest() != SHA:
        raise ValueError("Unexpected PDF dependency")
    return data


if __name__ == "__main__":
    with urlopen(URL, timeout=45) as response:
        sys.stdout.buffer.write(verified(response))
