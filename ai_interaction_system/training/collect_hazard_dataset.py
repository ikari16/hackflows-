"""自动采集 7 类远距非标突发路障（行车记录仪/公路视角）原始图像数据集.

使用 Bing (icrawler) 批量抓取 6 类突发路障 + 正常道路负样本（clear），
自动校验图像完整性、过滤过小/异常图片、MD5 去重，并生成原始清单 raw_manifest.jsonl。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import shutil
from pathlib import Path
from typing import Dict, List

from PIL import Image

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("collect_hazard_dataset")

# 每一类的多组中英文检索词（偏向行车记录仪 / 车载前挡风玻璃视角）
CLASS_QUERIES: Dict[str, List[str]] = {
    "landslide": [
        "highway landslide mudslide blocking road dashcam",
        "mountain road landslide debris blocking lane",
        "山体滑坡 阻断公路 行车记录仪",
        "泥石流 公路 塌方 现场",
    ],
    "fallen_tree": [
        "fallen tree blocking road dashcam driving",
        "tree fallen across highway road storm",
        "大树横倒 公路 阻断道路 行车记录仪",
        "倒伏树木 占道 公路",
    ],
    "rockfall": [
        "rockfall boulders on mountain road highway",
        "falling rocks debris on road dashcam",
        "公路 落石 塌方 碎石 占道",
        "山路 落石 行车记录仪",
    ],
    "flooded_road": [
        "flooded road deep water driving dashcam",
        "heavy rain flooded street highway car driving",
        "公路 深积水 漫水路段 行车记录仪",
        "暴雨 道路积水 涵洞积水 行车",
    ],
    "road_work": [
        "road construction cones barrier highway dashcam",
        "roadwork lane closure traffic cones driving view",
        "公路 临时施工 锥桶 围挡 行车记录仪",
        "高速 施工封道 警示锥",
    ],
    "animal_crossing": [
        "animal crossing highway road dashcam cow deer",
        "cows sheep walking on mountain road driving view",
        "牲畜 穿越公路 牛羊 占道 行车记录仪",
        "野生动物 横穿马路 行车记录仪",
    ],
    "clear": [
        "clear highway road driving view dashcam",
        "mountain road clear asphalt driving dashcam",
        "rainy road normal driving dashcam clear",
        "rural road trees shadow normal driving dashcam",
        "高速公路 正常行驶 路面 行车记录仪",
        "山区公路 正常路面 视野开阔 行车记录仪",
    ],
}

DEFAULT_TARGETS: Dict[str, int] = {
    "landslide": 60,
    "fallen_tree": 60,
    "rockfall": 60,
    "flooded_road": 55,
    "road_work": 55,
    "animal_crossing": 50,
    "clear": 120,
}


def md5_bytes(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()


def crawl_class_images(
    cls_name: str,
    queries: List[str],
    target_count: int,
    tmp_dir: Path,
    out_dir: Path,
    seen_hashes: set[str],
) -> List[Dict[str, str]]:
    from icrawler.builtin import BingImageCrawler

    out_dir.mkdir(parents=True, exist_ok=True)
    # 如果目录中已有图片，先计入
    records: List[Dict[str, str]] = []
    for existing in sorted(out_dir.glob("*.jpg")):
        try:
            raw = existing.read_bytes()
            h = md5_bytes(raw)
            seen_hashes.add(h)
            records.append({"class": cls_name, "image": str(existing)})
        except Exception:
            continue

    if len(records) >= target_count:
        logger.info("[%s] 已有 %d 张，跳过采集。", cls_name, len(records))
        return records[:target_count]

    per_query = max(20, int((target_count - len(records)) * 1.6 / max(1, len(queries))))

    for q_idx, query in enumerate(queries):
        if len(records) >= target_count:
            break
        q_dir = tmp_dir / f"{cls_name}_q{q_idx}"
        if q_dir.exists():
            shutil.rmtree(q_dir, ignore_errors=True)
        q_dir.mkdir(parents=True, exist_ok=True)

        logger.info("[%s] 采集关键词 (%d/%d): %s (目标补足至 %d 张)", cls_name, q_idx + 1, len(queries), query, target_count)
        try:
            crawler = BingImageCrawler(
                feeder_threads=2,
                parser_threads=2,
                downloader_threads=6,
                storage={"root_dir": str(q_dir)},
                log_level=logging.WARNING,
            )
            crawler.crawl(keyword=query, max_num=per_query)
        except Exception as exc:
            logger.warning("[%s] 关键词 '%s' 抓取异常: %s", cls_name, query, exc)
            continue

        for img_path in sorted(q_dir.glob("*")):
            if len(records) >= target_count:
                break
            if not img_path.is_file():
                continue
            try:
                with Image.open(img_path) as im:
                    im = im.convert("RGB")
                    w, h = im.size
                    # 过滤过小或极端长宽比的图片
                    if w < 280 or h < 180:
                        continue
                    ratio = w / float(h)
                    if ratio < 0.7 or ratio > 3.2:
                        continue
                    # 统一转存为 RGB JPEG
                    idx = len(records) + 1
                    dst = out_dir / f"{cls_name}_{idx:04d}.jpg"
                    im.save(dst, format="JPEG", quality=90)
                raw = dst.read_bytes()
                h_val = md5_bytes(raw)
                if h_val in seen_hashes:
                    dst.unlink(missing_ok=True)
                    continue
                seen_hashes.add(h_val)
                records.append({"class": cls_name, "image": str(dst), "query": query})
            except Exception:
                continue

        shutil.rmtree(q_dir, ignore_errors=True)

    logger.info("[%s] 采集完成：共 %d 张有效图片。", cls_name, len(records))
    return records


def main() -> None:
    parser = argparse.ArgumentParser(description="批量采集 7 类远距路障训练图片")
    parser.add_argument("--output-dir", type=Path, default=Path("training/dataset_v1"), help="数据集根目录")
    parser.add_argument("--scale", type=float, default=1.0, help="数量缩放系数（如 0.5 快速测试，1.0 完整版）")
    args = parser.parse_args()

    raw_dir = args.output_dir / "raw"
    tmp_dir = args.output_dir / "_tmp_crawl"
    raw_dir.mkdir(parents=True, exist_ok=True)
    tmp_dir.mkdir(parents=True, exist_ok=True)

    seen_hashes: set[str] = set()
    all_records: List[Dict[str, str]] = []

    for cls_name, queries in CLASS_QUERIES.items():
        target = max(10, int(DEFAULT_TARGETS[cls_name] * args.scale))
        recs = crawl_class_images(
            cls_name=cls_name,
            queries=queries,
            target_count=target,
            tmp_dir=tmp_dir,
            out_dir=raw_dir / cls_name,
            seen_hashes=seen_hashes,
        )
        all_records.extend(recs)

    shutil.rmtree(tmp_dir, ignore_errors=True)

    manifest_path = args.output_dir / "raw_manifest.jsonl"
    with manifest_path.open("w", encoding="utf-8") as f:
        for rec in all_records:
            # 转为相对路径便于跨机同步
            rel_img = os.path.relpath(rec["image"], args.output_dir)
            f.write(json.dumps({"class": rec["class"], "image": rel_img, "query": rec.get("query", "")}, ensure_ascii=False) + "\n")

    logger.info("全部采集完成！总计 %d 张，清单已写入 %s", len(all_records), manifest_path)


if __name__ == "__main__":
    main()
