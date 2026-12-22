"""Mandatory new-stock store reservations."""
import unittest
from unittest.mock import patch

from gina_sephora.data_io.validation import validate_uploads
from gina_sephora.domain.allocation import calculate_allocation
from gina_sephora.services.workflows import NEW_STOCK, calculate_for_mode
from tests.fixtures import existing_inputs
from tests.test_dm_inventory import fixture
from tests.test_platform import inputs


class MiniTests(unittest.TestCase):
    def test_benchmark_only_controls_sob(self):
        master, _ = inputs()
        sales = b"Material\tStore\tSales qty\tMini\nREF\t001\t3\t99\nREF\t002\t1\t\nMAT\t001\t0\t1\nMAT\t002\t20\t2"
        options = dict(use_benchmark=True, use_dm=True, use_mini=True)
        data = validate_uploads(master, sales, **options)
        self.assertFalse(data.errors)
        result = calculate_for_mode(NEW_STOCK, data, use_benchmark=True, use_dm=True, use_mini=True)
        rows = result.details
        self.assertEqual([1, 2, 0], rows["Mini 需求"].tolist())
        self.assertEqual([3, 1, 0], rows["常规实际出库"].tolist())
        self.assertEqual([5, 4, 1], rows["实际出库量"].tolist())
        self.assertEqual(10, result.summary.iloc[0]["含 DM 和 Mini 目标量合计"])
        self.assertIn("003", " ".join(result.notices))

    def test_mini_without_dm_blank_and_duplicates(self):
        data = validate_uploads(*existing_inputs(records=[
            ["A", "001", 2, 1], ["A", "001", 2, 3], ["A", "002", "", 0],
            ["B", "001", 3, 1], ["B", "001", 4, 1],
        ]), use_mini=True)
        result = calculate_for_mode(NEW_STOCK, data, use_mini=True)
        rows = result.details
        self.assertEqual([4, 0, 0, 2, 0, 0], rows["Sales qty"].tolist())
        self.assertEqual([2, 0, 0, 0, 0, 0], rows["Mini 实际出库"].tolist())
        self.assertEqual([8, 0], result.summary["实际出库合计"].tolist())
        self.assertIn("Mini 空白 1 店", " ".join(result.notices))
        self.assertIn("重复值不一致", " ".join(result.notices))
        self.assertTrue(rows.loc[rows.Material.eq("B"), "最终分配量"].isna().all())

    def test_exact_short_and_zero_sales(self):
        for stock, sales_qty, shipped in [(7, 1, 0), (8, 1, 8), (15, 0, 8)]:
            sku, stores, sales = fixture(stock)
            sales["Mini"] = [2, 3]
            sales["Sales qty"] = sales_qty
            result = calculate_allocation(sku, stores, sales, ["CDC2", "CDC3"], use_mini=True, use_dm=True)
            summary = result.summary.iloc[0]
            self.assertEqual(shipped, summary["实际出库合计"])
            self.assertEqual(stock - shipped, summary["剩余库存"])
            self.assertEqual(0, summary["常规实际出库合计"])
            self.assertEqual(3 if shipped else 0, summary["DM 实际出库合计"])
            self.assertEqual(5 if shipped else 0, summary["Mini 实际出库合计"])
            if not shipped:
                self.assertIn("Mini 库存不足", summary["状态"])
                self.assertTrue(result.details["最终分配量"].isna().all())

    def test_cdc_reservation_infeasible_vs_sob_shortage(self):
        sku, stores, sales = fixture(12)
        sku[["CDC2", "CDC3", "CDC5"]] = [4, 4, 4]
        for mini, shipped in [(8, 0), (7, 8)]:
            sales["Mini"] = mini
            result = calculate_allocation(sku, stores.iloc[:1], sales.iloc[:1], ["CDC2", "CDC3", "CDC5"],
                                          use_mini=True, use_dm=True)
            row = result.details.iloc[0]
            self.assertEqual(shipped, row["实际出库量"])
            self.assertEqual(12 - shipped, result.summary.iloc[0]["剩余库存"])
            if shipped:
                self.assertEqual(4, row["缺货量"])
                self.assertEqual(7, row["Mini 实际出库"])
            else:
                self.assertIn("出库受限", row["状态"])
                self.assertEqual(0, row["DM 实际出库"])

    def test_invalid_mini_and_unconfirmed_dispatch(self):
        sku, stores, sales = fixture()
        for bad in [-1, 1.5, "-", True]:
            sales["Mini"] = bad
            result = calculate_allocation(sku, stores, sales, ["CDC2", "CDC3"], use_mini=True)
            self.assertIn("Mini 数据异常", result.summary.iloc[0]["状态"])
        sales["Mini"] = 2
        with patch("gina_sephora.domain.allocation.dispatch_warehouses", side_effect=ValueError("timeout")):
            result = calculate_allocation(sku, stores, sales, ["CDC2", "CDC3"], use_mini=True)
        self.assertTrue(result.summary["Mini 实际出库合计"].isna().all())
        self.assertTrue(result.details.iloc[:2]["Mini 实际出库"].isna().all())
