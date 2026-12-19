"""扩充 7 类远距非标突发路障数据集至 ~1200+ 张（兼容复用 dataset_v1 已有图片并严格去重）.

重点加强：
1. 每类危险路障扩充至 140~160 张（特别加强易混淆的 flooded_road、rockfall、landslide、animal_crossing）
2. 正常道路负样本 clear 扩充至 280 张（包含雨天反光路面、树影斑驳公路、隧道、夜间正常道路、以及少量展台/室内非道路负样本，显著压低真实使用与展台演示误报）
3. 保留 dataset_v1 原有 69 张 val.jsonl 不泄露进训练集，同时扩充独立分层验证集 val_v2.jsonl
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import random
import shutil
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Set

from PIL import Image

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from robot_ai.brain.hazard_detector import HAZARD_CATALOG, crop_distant_horizon_roi

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("collect_hazard_v2")

CLASS_QUERIES_V2: Dict[str, List[str]] = {
    "landslide": [
        "highway landslide mudslide blocking road dashcam",
        "mountain road landslide debris blocking lane",
        "mudslide covering asphalt highway driving view",
        "earth landslide collapse onto rural road",
        "山体滑坡 阻断公路 行车记录仪",
        "泥石流 公路 塌方 现场 实拍",
        "国道 省道 山体滑坡 泥土 占道",
        "暴雨 山体滑坡 道路中断 实拍",
    ],
    "fallen_tree": [
        "fallen tree blocking road dashcam driving",
        "tree fallen across highway road storm",
        "uprooted tree blocking country lane car view",
        "large tree branch fallen on asphalt road",
        "大树横倒 公路 阻断道路 行车记录仪",
        "倒伏树木 占道 公路 实拍",
        "台风 吹倒大树 横在马路 行车",
        "山路 树倒 阻断交通 现场",
    ],
    "rockfall": [
        "rockfall boulders on mountain road highway",
        "falling rocks debris on road dashcam",
        "large boulders blocking mountain highway lane",
        "stone rock slide scattered on asphalt road",
        "公路 落石 塌方 碎石 占道",
        "山路 落石 行车记录仪 现场",
        "川藏线 落石 砸在路面 实拍",
        "高速 山体落石 巨石 阻断车道",
    ],
    "flooded_road": [
        "flooded road deep water driving dashcam",
        "heavy rain flooded street highway car driving",
        "car driving through deep flood water road",
        "submerged asphalt road underpass flooding",
        "flooded highway water covering lanes driving view",
        "公路 深积水 漫水路段 行车记录仪",
        "暴雨 道路积水 涵洞积水 行车 实拍",
        "城市内涝 马路积水 汽车涉水 视角",
        "农村公路 漫水桥 积水 实拍",
    ],
    "road_work": [
        "road construction cones barrier highway dashcam",
        "roadwork lane closure traffic cones driving view",
        "orange traffic cones road repair asphalt highway",
        "highway maintenance barricade sign driving dashcam",
        "公路 临时施工 锥桶 围挡 行车记录仪",
        "高速 施工封道 警示锥 实拍",
        "道路维修 路障 水马 锥桶 视角",
        "占道施工 橙色雪糕筒 公路 行车",
    ],
    "animal_crossing": [
        "animal crossing highway road dashcam cow deer",
        "cows sheep walking on mountain road driving view",
        "deer crossing asphalt road front of car dashcam",
        "horses cattle blocking rural road driving",
        "wild boar dog crossing highway dashcam",
        "牲畜 穿越公路 牛羊 占道 行车记录仪",
        "牦牛 羊群 横穿公路 川藏线 行车",
        "野生动物 横穿马路 行车记录仪 实拍",
    ],
    "clear": [
        "clear highway road driving view dashcam",
        "mountain road clear asphalt driving dashcam",
        "rainy road normal driving dashcam clear wet asphalt",
        "rural road trees shadow normal driving dashcam",
        "highway tunnel driving inside clear road dashcam",
        "night highway driving normal traffic dashcam",
        "suburban asphalt road sunny driving front view",
        "winding mountain highway clear road scenic driving",
        "高速公路 正常行驶 路面 行车记录仪",
        "山区公路 正常路面 视野开阔 行车记录仪",
        "雨天 正常驾驶 湿滑路面 行车记录仪",
        "国道 省道 正常畅通路面 驾驶视角",
        "夜晚 高速公路 正常行驶 行车记录仪",
        "office desk indoor table room background photo",
    ],
}

TARGETS_V2: Dict[str, int] = {
    "landslide": 160,
    "fallen_tree": 160,
    "rockfall": 160,
    "flooded_road": 170,
    "road_work": 150,
    "animal_crossing": 150,
    "clear": 280,
}


def md5_bytes(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()


def dhash_image(im: Image.Image, hash_size: int = 8) -> str:
    """简单感知哈希去重（过滤不同压缩率/尺寸的重复图）."""
    gray = im.convert("L").resize((hash_size + 1, hash_size), Image.Resampling.BILINEAR)
    px = list(gray.getdata())
    bits = []
    for row in range(hash_size):
        offset = row * (hash_size + 1)
        for col in range(hash_size):
            bits.append("1" if px[offset + col] > px[offset + col + 1] else "0")
    return "".join(bits)


def crawl_class_v2(
    cls_name: str,
    queries: List[str],
    target_count: int,
    v1_raw_dir: Path,
    out_dir: Path,
    tmp_dir: Path,
    seen_md5: Set[str],
    seen_dhash: Set[str],
) -> List[Dict[str, str]]:
    from icrawler.builtin import BingImageCrawler

    out_dir.mkdir(parents=True, exist_ok=True)
    records: List[Dict[str, str]] = []

    # 1. 先复用已有文件（含 dataset_v1 或本目录已有图）
    seed_sources: List[Path] = []
    if out_dir.exists():
        seed_sources.extend(sorted(out_dir.glob("*.jpg")))
    v1_cls_dir = v1_raw_dir / cls_name
    if v1_cls_dir.exists() and v1_cls_dir.resolve() != out_dir.resolve():
        seed_sources.extend(sorted(v1_cls_dir.glob("*.jpg")))

    for src in seed_sources:
        try:
            raw = src.read_bytes()
            h_md5 = md5_bytes(raw)
            if h_md5 in seen_md5:
                continue
            with Image.open(src) as im:
                im_rgb = im.convert("RGB")
                dh = dhash_image(im_rgb)
                if dh in seen_dhash:
                    continue
                seen_md5.add(h_md5)
                seen_dhash.add(dh)
                dst = out_dir / src.name
                if src.resolve() != dst.resolve():
                    shutil.copy2(src, dst)
                records.append({"class": cls_name, "image": str(dst), "source": "v1_seed"})
        except Exception:
            continue

    logger.info("[%s] 复用已有高质量图 %d 张，目标扩充至 %d 张...", cls_name, len(records), target_count)
    if len(records) >= target_count:
        return records[:target_count]

    per_query = max(25, int((target_count - len(records)) * 1.9 / max(1, len(queries))))

    for q_idx, query in enumerate(queries):
        if len(records) >= target_count:
            break
        q_dir = tmp_dir / f"{cls_name}_q{q_idx}"
        if q_dir.exists():
            shutil.rmtree(q_dir, ignore_errors=True)
        q_dir.mkdir(parents=True, exist_ok=True)

        logger.info("[%s] (%d/%d) 抓取: %s (当前 %d/%d)", cls_name, q_idx + 1, len(queries), query, len(records), target_count)
        try:
            crawler = BingImageCrawler(
                feeder_threads=2,
                parser_threads=2,
                downloader_threads=10,
                storage={"root_dir": str(q_dir)},
                log_level=logging.WARNING,
            )
            crawler.crawl(keyword=query, max_num=per_query)
        except Exception as exc:
            logger.warning("[%s] 抓取异常 '%s': %s", cls_name, query, exc)
            continue

        for img_path in sorted(q_dir.glob("*")):
            if len(records) >= target_count:
                break
            if not img_path.is_file():
                continue
            try:
                with Image.open(img_path) as im:
                    im_rgb = im.convert("RGB")
                    w, h = im_rgb.size
                    if w < 300 or h < 190:
                        continue
                    ratio = w / float(h)
                    if ratio < 0.75 or ratio > 3.0:
                        continue
                    dh = dhash_image(im_rgb)
                    if dh in seen_dhash:
                        continue
                    idx = len(records) + 1
                    dst = out_dir / f"{cls_name}_v2_{idx:04d}.jpg"
                    im_rgb.save(dst, format="JPEG", quality=92)
                raw = dst.read_bytes()
                h_md5 = md5_bytes(raw)
                if h_md5 in seen_md5:
                    dst.unlink(missing_ok=True)
                    continue
                seen_md5.add(h_md5)
                seen_dhash.add(dh)
                records.append({"class": cls_name, "image": str(dst), "source": query})
            except Exception:
                continue

        shutil.rmtree(q_dir, ignore_errors=True)

    logger.info("[%s] 扩充完成：共 %d 张唯一有效图片。", cls_name, len(records))
    return records


def main() -> None:
    parser = argparse.ArgumentParser(description="扩充 7 类路障数据集至 v2 (~1200+ 张)")
    parser.add_argument("--v1-dir", type=Path, default=Path("training/dataset_v1"))
    parser.add_argument("--v2-dir", type=Path, default=Path("training/dataset_v2"))
    parser.add_argument("--val-ratio", type=float, default=0.15)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    raw_dir = args.v2_dir / "raw"
    roi_dir = args.v2_dir / "roi"
    tmp_dir = args.v2_dir / "_tmp_crawl"
    raw_dir.mkdir(parents=True, exist_ok=True)
    roi_dir.mkdir(parents=True, exist_ok=True)
    tmp_dir.mkdir(parents=True, exist_ok=True)

    # 读取 v1 val 集合文件名，确保严格不泄露进 v2 训练集（便于同基准公平对比 v1 vs v2！）
    v1_val_names: Set[str] = set()
    v1_val_file = args.v1_dir / "val.jsonl"
    if v1_val_file.exists():
        for line in v1_val_file.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            v1_val_names.add(Path(r["image"]).name)
    logger.info("锁定 v1 验证集 %d 张图片，严格不进入 v2 训练集。", len(v1_val_names))

    seen_md5: Set[str] = set()
    seen_dhash: Set[str] = set()
    by_class: Dict[str, List[Dict[str, Any]]] = defaultdict(list)

    for cls_name, queries in CLASS_QUERIES_V2.items():
        recs = crawl_class_v2(
            cls_name=cls_name,
            queries=queries,
            target_count=TARGETS_V2[cls_name],
            v1_raw_dir=args.v1_dir / "raw",
            out_dir=raw_dir / cls_name,
            tmp_dir=tmp_dir,
            seen_md5=seen_md5,
            seen_dhash=seen_dhash,
        )
        for rec in recs:
            src_p = Path(rec["image"])
            roi_bytes = crop_distant_horizon_roi(src_p.read_bytes(), target_width=512)
            roi_rel = Path("roi") / cls_name / src_p.name
            roi_abs = args.v2_dir / roi_rel
            roi_abs.parent.mkdir(parents=True, exist_ok=True)
            roi_abs.write_bytes(roi_bytes)

            raw_rel = Path("raw") / cls_name / src_p.name
            by_class[cls_name].append(
                {
                    "id": f"{cls_name}_{src_p.stem}",
                    "hazard": cls_name,
                    "image": str(roi_rel),
                    "raw_image": str(raw_rel),
                    "is_v1_val": src_p.name in v1_val_names,
                }
            )

    shutil.rmtree(tmp_dir, ignore_errors=True)

    rng = random.Random(args.seed)
    train_rows: List[Dict[str, Any]] = []
    val_rows: List[Dict[str, Any]] = []
    v1_val_rows: List[Dict[str, Any]] = []
    stats: Dict[str, Any] = {"per_class": {}}

    for cls_name in HAZARD_CATALOG.keys():
        items = by_class.get(cls_name, [])
        locked_val = [x for x in items if x["is_v1_val"]]
        pool = [x for x in items if not x["is_v1_val"]]
        rng.shuffle(pool)

        target_val = max(len(locked_val), int(round(len(items) * args.val_ratio)))
        extra_val_n = max(0, target_val - len(locked_val))
        cls_val = locked_val + pool[:extra_val_n]
        cls_train = pool[extra_val_n:]

        v1_val_rows.extend(locked_val)
        val_rows.extend(cls_val)

        # 训练集：ROI + 原图双视角增强（让模型无论近拍屏幕还是远距前挡风玻璃都稳！）
        for it in cls_train:
            train_rows.append(it)
            aug = dict(it)
            aug["id"] = it["id"] + "_full"
            aug["image"] = it["raw_image"]
            train_rows.append(aug)

        stats["per_class"][cls_name] = {
            "total_unique": len(items),
            "train_unique": len(cls_train),
            "val_total": len(cls_val),
            "v1_val_locked": len(locked_val),
        }

    rng.shuffle(train_rows)
    stats["total_unique"] = sum(v["total_unique"] for v in stats["per_class"].values())
    stats["total_train_with_aug"] = len(train_rows)
    stats["total_val"] = len(val_rows)
    stats["v1_val_benchmark"] = len(v1_val_rows)

    for fname, rows in [
        ("train.jsonl", train_rows),
        ("val.jsonl", val_rows),
        ("val_v1_locked.jsonl", v1_val_rows),
    ]:
        p = args.v2_dir / fname
        with p.open("w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")

    (args.v2_dir / "dataset_stats.json").write_text(
        json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    logger.info(
        "dataset_v2 构建完成！总唯一图=%d | 训练集(含双视角)=%d | 扩展验证集=%d | v1锁定基准=%d",
        stats["total_unique"],
        stats["total_train_with_aug"],
        stats["total_val"],
        stats["v1_val_benchmark"],
    )


if __name__ == "__main__":
    main()
