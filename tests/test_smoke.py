import platform
import struct
import sys


def test_python_version():
    assert sys.version_info[:2] == (3, 12)


def test_import_package():
    import easywinwork
    from easywinwork import cli

    assert easywinwork.__version__
    assert cli.main


def test_bitness_reported():
    assert struct.calcsize("P") * 8 in (32, 64)
    assert platform.system() == "Windows"
