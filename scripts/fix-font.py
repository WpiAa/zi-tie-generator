#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""把 OTS 不认的 TTF 修成浏览器可加载的版本。

典型症状：Chrome / Edge 报
    OTS parsing error: vmtx: Failed to read side bearing ...
原因：字体里 vmtx / vhea（竖排度量）表损坏或与 hmtx 行数不一致。
处理：删掉这两张可选表（只影响竖排），并可选改写英文 name，
      避免和系统字体同名（例如 family 写成 SimSun 会被系统的「宋体」吞掉）。

用法：
    python scripts/fix-font.py <输入.ttf> [输出.ttf] [--rename=新英文族名] [--rename-cn=新中文族名]

--rename 改英文族名（避免与系统字体撞名），--rename-cn 改中文族名（Windows 字体列表显示用）。
都不带时只做表结构修复，字体名保持原样。
"""
import math
import os
import struct
import sys

DROP = {"vmtx", "vhea"}


def checksum(data):
    data = bytes(data) + b"\0" * ((4 - len(data) % 4) % 4)
    return sum(struct.unpack(">%dI" % (len(data) // 4), data)) & 0xFFFFFFFF


def read_sfnt(raw):
    sfnt, count = struct.unpack(">IH", raw[:6])
    tables = {}
    for index in range(count):
        tag, _, offset, length = struct.unpack(">4sIII", raw[12 + 16 * index:28 + 16 * index])
        tables[tag.decode("latin1")] = bytearray(raw[offset:offset + length])
    return sfnt, tables


def build_name(name, replacements):
    fmt, count, string_offset = struct.unpack(">HHH", name[:6])
    records = []
    for index in range(count):
        pid, eid, lid, nid, length, offset = struct.unpack(
            ">HHHHHH", name[6 + 12 * index:18 + 12 * index])
        payload = bytes(name[string_offset + offset:string_offset + offset + length])
        records.append((pid, eid, lid, nid, payload))
    records.sort(key=lambda record: record[:4])
    strings = bytearray()
    entries = bytearray()
    for pid, eid, lid, nid, payload in records:
        payload = replacements.get((pid, eid, lid, nid), payload)
        entries += struct.pack(">HHHHHH", pid, eid, lid, nid, len(payload), len(strings))
        strings += payload
    return struct.pack(">HHH", 0, len(records), 6 + 12 * len(records)) + entries + strings


def build_sfnt(sfnt, tables):
    tags = sorted(tables)
    count = len(tags)
    selector = int(math.log2(count))
    search_range = 16 * (2 ** selector)
    header = struct.pack(">IHHHH", sfnt, count, search_range, selector, count * 16 - search_range)

    head = tables.get("head")
    if head is not None:
        head[8:12] = b"\0\0\0\0"

    directory = bytearray()
    body = bytearray()
    offset = 12 + 16 * count
    for tag in tags:
        data = bytes(tables[tag])
        padding = (4 - len(data) % 4) % 4
        directory += struct.pack(">4sIII", tag.encode("latin1"), checksum(data), offset, len(data))
        body += data + b"\0" * padding
        offset += len(data) + padding

    font = bytearray(header + directory + body)
    if head is not None:
        adjust = (0xB1B0AFBA - checksum(font)) & 0xFFFFFFFF
        entry = 12 + 16 * tags.index("head")
        data_offset = struct.unpack(">I", font[entry + 8:entry + 12])[0]
        font[data_offset + 8:data_offset + 12] = struct.pack(">I", adjust)
    return font


def main():
    args = [arg for arg in sys.argv[1:] if not arg.startswith("--")]
    rename = None
    rename_cn = None
    for arg in sys.argv[1:]:
        if arg.startswith("--rename="):
            rename = arg.split("=", 1)[1]
        elif arg.startswith("--rename-cn="):
            rename_cn = arg.split("=", 1)[1]
    if not args:
        print(__doc__)
        return 1
    source = args[0]
    target = args[1] if len(args) > 1 else os.path.splitext(source)[0] + ".fixed.ttf"

    raw = open(source, "rb").read()
    sfnt, tables = read_sfnt(raw)
    dropped = [tag for tag in list(tables) if tag in DROP]
    for tag in dropped:
        tables.pop(tag)

    replacements = {}
    if rename:
        # Windows / Unicode 记录按 UTF-16BE，PostScript 名同样按 UTF-16BE 编码；
        # Mac 记录（platform 1）用单字节。
        def utf16(text):
            return text.encode("utf-16-be")
        postscript = rename.replace(" ", "-")
        for pid, eid, lid in ((3, 1, 0x409),):
            replacements[(pid, eid, lid, 1)] = utf16(rename)
            replacements[(pid, eid, lid, 4)] = utf16(rename)
            replacements[(pid, eid, lid, 6)] = utf16(postscript)
        replacements[(1, 0, 0, 1)] = rename.encode("latin1")
        replacements[(1, 0, 0, 4)] = rename.encode("latin1")
        replacements[(1, 0, 0, 6)] = postscript.encode("latin1")
    if rename_cn:
        # 中文记录（简体中文 language id 0x804）：Windows 字体列表按这里显示
        for nid in (1, 4, 6, 16):
            replacements[(3, 1, 0x804, nid)] = rename_cn.encode("utf-16-be")
    if replacements:
        tables["name"] = bytearray(build_name(bytes(tables["name"]), replacements))

    font = build_sfnt(sfnt, tables)
    open(target, "wb").write(font)
    print("in:", source)
    print("out:", target, len(raw), "->", len(font), "bytes")
    print("dropped:", ", ".join(dropped) or "(none)")
    if rename:
        print("renamed:", rename)
    return 0


if __name__ == "__main__":
    sys.exit(main())
