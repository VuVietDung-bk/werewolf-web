"""Copy an ImageGen source into the project and produce its small build asset.

Only deterministic nearest-neighbor delivery sizing; no creative retouching.
"""

import argparse
from pathlib import Path
import shutil
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--key', required=True)
    args = parser.parse_args()
    if not args.key.isascii() or not args.key.replace('-', '').isalpha():
        raise SystemExit('Invalid asset key')
    source = ROOT / 'docs/art-source/v2' / f'role-{args.key}-source.png'
    target = ROOT / 'frontend/public/assets/v2' / f'role-{args.key}-v2-128.png'
    if source.exists() or target.exists():
        raise SystemExit('Refusing to overwrite a published asset')
    with Image.open(args.source) as picture:
        if picture.width != picture.height:
            raise SystemExit('Expected a square icon')
        if picture.mode != 'RGBA' or picture.getextrema()[3][0] != 0:
            raise SystemExit('Expected transparent alpha')
        thumb = picture.resize((128, 128), Image.Resampling.NEAREST)
        target.parent.mkdir(parents=True, exist_ok=True)
        thumb.save(target, format='PNG', optimize=True)
    source.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(args.source, source)
    print(
        f'{source.relative_to(ROOT)} -> {target.relative_to(ROOT)} ({target.stat().st_size} bytes)'
    )


if __name__ == '__main__':
    main()
