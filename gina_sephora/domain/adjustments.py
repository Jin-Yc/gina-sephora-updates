"""Inventory-backed DM demand and result columns; reserved warehouse limits."""
from dataclasses import dataclass

import pandas as pd


@dataclass(frozen=True)
class WarehouseLimit:
    threshold: int
    percentage: int


def limit_warehouse_stocks(stocks: dict[str, int], limits=None) -> dict[str, int]:
    """Strictly above threshold, floor the percentage of the original stock."""
    effective = dict(stocks)
    for warehouse, limit in (limits or {}).items():
        if warehouse not in stocks:
            raise ValueError(f"库存限制指定了未知仓库：{warehouse}")
        if limit.threshold < 0 or int(limit.threshold) != limit.threshold:
            raise ValueError("库存阈值必须是非负整数。")
        if not 0 <= limit.percentage <= 100 or int(limit.percentage) != limit.percentage:
            raise ValueError("库存比例必须是 0 到 100 的整数百分比。")
        if stocks[warehouse] > limit.threshold:
            effective[warehouse] = stocks[warehouse] * limit.percentage // 100
    return effective


def _dm_values(frame, key, allowed):
    if "DM" not in frame:
        raise ValueError(f"启用 DM 时，{key} 必须包含 DM 列。")
    values = frame["DM"].map(lambda value: "0" if pd.isna(value) or str(value).strip() == "" else str(value).strip())
    numeric = pd.to_numeric(values, errors="coerce")
    if not numeric.isin(allowed).all():
        raise ValueError(f"{key} 的 DM 只能填写 {sorted(allowed)}，空白视为 0。")
    return dict(zip(frame[key], numeric.astype(int)))


def dm_rules(total: int, flagged: int) -> tuple[dict[int, str], dict[int, str]]:
    """Current counts override legacy codes. Equal store sets have no conflict."""
    rules = {251: "flagged", 315: "all", flagged: "flagged", total: "all", 0: "none"}
    conflicts = {}
    if total == 251 and flagged != total:
        conflicts[251] = (f"SKU DM=251 与旧模板规则冲突。本次按全部 251 家店分配。"
                          f"如只分给 DM=1 的门店，请填写 {flagged}。")
    if flagged == 315 and total != flagged:
        conflicts[315] = (f"SKU DM=315 与旧模板规则冲突。本次只分给 DM=1 的 315 家店。"
                          f"如需分给全部门店，请填写 {total}。")
    return rules, conflicts


def dm_requirements(sku, stores, *, enabled=False) -> dict[str, dict[str, int]]:
    """DM is a mandatory one-unit demand, reserved before normal SOB allocation."""
    if not enabled:
        return {material: {store: 0 for store in stores["store"]} for material in sku["Material"]}
    store_dm = _dm_values(stores, "store", {0, 1})
    rules, _ = dm_rules(len(store_dm), sum(store_dm.values()))
    sku_dm = _dm_values(sku, "Material", set(rules))
    return {material: {store: int(rules[code] == "all" or (rules[code] == "flagged" and flag == 1))
                       for store, flag in store_dm.items()} for material, code in sku_dm.items()}


def apply_dm_adjustment(details, summary, stores, *, enabled=False):
    """Attach DM metadata after the shared inventory-backed dispatch, never add units."""
    details, summary = details.copy(), summary.copy()
    # Each eligible store requires one unit, even when dispatch is paused.
    summary["SKU DM"] = summary["DM 需求合计"]
    store_dm = _dm_values(stores, "store", {0, 1}) if enabled else (
        dict(zip(stores["store"], stores["DM"])) if "DM" in stores else {}
    )
    details["SKU DM"] = details["Material"].map(summary.set_index("Material")["SKU DM"])
    details["门店 DM"] = details["Store"].map(store_dm).replace("", 0).fillna(0)
    # Retain the former column for existing exports, now explicitly actual DM shipments.
    details["DM 加量"] = details["DM 实际出库"]
    summary["DM 加量合计"] = summary["DM 实际出库合计"]
    return details, summary
