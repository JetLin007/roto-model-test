"""checksum.py 单元测试."""

import pytest

from pylon_bms.checksum import (
    ascii_to_length,
    frame_checksum,
    frame_checksum_from_members,
    hex_decode,
    hex_encode,
    lchksum,
    make_length,
    split_length,
    verify_frame,
    verify_length,
)


class TestHexCodec:
    def test_hex_encode_simple(self):
        assert hex_encode(b"\x46\x42") == b"4642"

    def test_hex_decode_simple(self):
        assert hex_decode(b"4642") == b"\x46\x42"

    def test_roundtrip(self):
        for raw in [b"", b"\x00", b"\x01\x02\x03", b"\xFF\xFE"]:
            assert hex_decode(hex_encode(raw)) == raw

    def test_hex_decode_str_input(self):
        assert hex_decode("4642") == b"\x46\x42"

    def test_hex_decode_odd_length(self):
        with pytest.raises(ValueError):
            hex_decode(b"464")

    def test_hex_decode_invalid_chars(self):
        with pytest.raises(ValueError):
            hex_decode(b"ZZZZ")


class TestLchksum:
    """参考协议文档示例：INFO len=18 (0x12) 时 LCHKSUM=0xD → LENGTH=0xD012"""

    def test_doc_example(self):
        # LENID=0x012 (18)
        # nibbles: D11D8=0000, D7D4=0001, D3D0=0010 → sum=3, mod16=3, 取反+1=13=0xD
        assert lchksum(18) == 0xD
        assert make_length(18) == 0xD012

    def test_lchksum_zero(self):
        # LENID=0: 3 个 nibble 都是 0, sum=0, lchksum = (16 - 0) % 16 = 0
        assert lchksum(0) == 0
        assert make_length(0) == 0x0000

    def test_lchksum_boundary(self):
        assert lchksum(0xFFF)  # 不应抛
        assert make_length(0xFFF) <= 0xFFFF

    def test_lchksum_out_of_range(self):
        with pytest.raises(ValueError):
            lchksum(0x1000)
        with pytest.raises(ValueError):
            lchksum(-1)

    def test_split_and_verify(self):
        for lenid in [0, 1, 17, 18, 100, 4095]:
            length = make_length(lenid)
            lch, lid = split_length(length)
            assert lid == lenid
            assert lch == lchksum(lenid)
            assert verify_length(length)

    def test_verify_length_false(self):
        # 手工把 LCHKSUM 改坏
        length = make_length(18)  # 0xD012
        bad = (0x7 << 12) | (length & 0xFFF)  # 把高 nibble 改成 7
        assert not verify_length(bad)


class TestFrameChecksum:
    def test_doc_example(self):
        """PYLON 协议文档示例帧自洽校验.

        用真实的 build_frame 构造一帧，验证 frame_checksum 与帧内实际 CHKSUM 一致。
        这样可以交叉验证：build_frame 内部计算 + frame_checksum 外部计算 = 相同值。
        """
        from pylon_bms.pylon_client import build_frame

        # 构造一个有非空 INFO 的帧
        frame = build_frame(0x20, 2, 0x46, 0x4F, b"")

        # frame_checksum 应对除 SOI/CHKSUM/EOI 外的所有 ASCII 累加
        calc = frame_checksum(frame)
        stored = int(frame[-5:-1].decode("ascii"), 16)
        assert calc == stored

        # 再用 frame_checksum_from_members 验证
        chk_members = frame_checksum_from_members(
            frame[1:3], frame[3:5], frame[5:7], frame[7:9],
            frame[9:13], frame[13:-5],
        )
        assert chk_members == calc

    def test_checksum_from_members_consistency(self):
        # 两种计算方式应一致
        ver = b"20"
        adr = b"02"
        cid1 = b"46"
        cid2 = b"42"
        info = b"FF"  # 1 字节 info → HEX 后 2 字节
        length_val = make_length(len(info))  # len=2
        length_ascii = f"{length_val:04X}".encode("ascii")

        chk1 = frame_checksum_from_members(ver, adr, cid1, cid2, length_ascii, info)

        frame_no_chk = b"~" + ver + adr + cid1 + cid2 + length_ascii + info + b"0000\r"
        chk2 = frame_checksum(frame_no_chk)
        assert chk1 == chk2

    def test_checksum_roundtrip(self):
        # 构造完整帧 + 计算 CHKSUM + 替换占位 + 再验证
        ver = b"20"
        adr = b"02"
        cid1 = b"46"
        cid2 = b"42"
        info = b"FF"
        length_val = make_length(len(info))
        length_ascii = f"{length_val:04X}".encode("ascii")
        chk = frame_checksum_from_members(ver, adr, cid1, cid2, length_ascii, info)
        full = b"~" + ver + adr + cid1 + cid2 + length_ascii + info + f"{chk:04X}".encode("ascii") + b"\r"
        assert verify_frame(full)


class TestVerifyFrame:
    def test_verify_valid(self):
        # 手工构造一帧
        from pylon_bms.checksum import make_length, frame_checksum_from_members

        ver = b"20"
        adr = b"02"
        cid1 = b"46"
        cid2 = b"42"
        info = b"FF"
        length_val = make_length(len(info))
        length_ascii = f"{length_val:04X}".encode("ascii")
        chk = frame_checksum_from_members(ver, adr, cid1, cid2, length_ascii, info)
        full = (
            b"~" + ver + adr + cid1 + cid2 + length_ascii + info
            + f"{chk:04X}".encode("ascii") + b"\r"
        )
        assert verify_frame(full)

    def test_verify_bad_checksum(self):
        from pylon_bms.checksum import make_length, frame_checksum_from_members

        ver = b"20"
        adr = b"02"
        cid1 = b"46"
        cid2 = b"42"
        info = b"FF"
        length_val = make_length(len(info))
        length_ascii = f"{length_val:04X}".encode("ascii")
        chk = frame_checksum_from_members(ver, adr, cid1, cid2, length_ascii, info)
        # 把 CHKSUM 改坏：翻转最后一位
        bad_chk = f"{chk ^ 0x0001:04X}".encode("ascii")
        full = b"~" + ver + adr + cid1 + cid2 + length_ascii + info + bad_chk + b"\r"
        assert not verify_frame(full)

    def test_verify_short_frame(self):
        assert not verify_frame(b"~AB\r")
