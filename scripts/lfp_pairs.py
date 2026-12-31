"""Split Lytro Desktop pairs (IMG.lfp + IMG-stk.lfp) into RAW/TXT and Lytro's own
rendered slices, for comparing against our renderers.

    python scripts/lfp_pairs.py <folder> <outdir>
"""
import glob
import json
import os
import struct
import sys

STUDIO = os.environ.get("EXTRASTUDIO", os.path.join(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))), "ExtraStudio"))
sys.path.insert(0, STUDIO)
from extralytro import formats  # noqa: E402


def components(path):
    """(package metadata, {sha1 name: bytes})"""
    d, pos, meta, parts = open(path, "rb").read(), 0, None, {}
    while pos + 16 <= len(d) and d[pos + 1:pos + 3] == b"LF":
        n = struct.unpack(">I", d[pos + 12:pos + 16])[0]
        if n:
            name = d[pos + 16:pos + 96].rstrip(b"\0").decode("ascii")
            body = d[pos + 96:pos + 96 + n]
            if d[pos + 3:pos + 4] == b"M":
                meta = json.loads(body.rstrip(b"\0"))
            else:
                parts[name] = body
            pos += 96 + n
        else:
            pos += 16
        while pos < len(d) and d[pos] == 0:
            pos += 1
    return meta, parts


def main():
    src, out = sys.argv[1:3]
    os.makedirs(out, exist_ok=True)
    for p in sorted(glob.glob(os.path.join(src, "*.lfp"))):
        stem = os.path.splitext(os.path.basename(p))[0]
        meta, parts = components(p)
        pic = meta["picture"]
        if stem.endswith("-stk"):
            acc = next(a for a in pic["accelerationArray"] if "refocusStack" in a["type"])
            json.dump(acc, open(os.path.join(out, stem + ".json"), "w"), indent=1)
            print(stem, json.dumps(acc)[:900])
            for i, im in enumerate(acc["vendorContent"]["imageArray"]):
                open(os.path.join(out, f"{stem[:-4]}_lytro{i:02d}.jpg"), "wb").write(parts[im["imageRef"]])
        else:
            fr = pic["frameArray"][0]["frame"]
            md, pm = (json.loads(parts[fr[k]].rstrip(b"\0")) for k in ("metadataRef", "privateMetadataRef"))
            open(os.path.join(out, stem + ".RAW"), "wb").write(parts[fr["imageRef"]])
            json.dump(formats.lfp_to_txt_json(md, pm), open(os.path.join(out, stem + ".TXT"), "w"))
            print(stem, "lens", json.dumps(md["devices"].get("lens"))[:300], "iso", md["devices"]["sensor"].get("iso"),
                  "shutter", json.dumps(md["devices"].get("shutter"))[:120])


if __name__ == "__main__":
    main()
