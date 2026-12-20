import unittest

from common.prop_sizing import order_plan, size_of, target_notional_usd

LIMITS = {"max_mdd_pct": 6, "max_day_loss_pct": 3}


class SizeTests(unittest.TestCase):
    def test_mdd_limit_binds(self):
        self.assertAlmostEqual(size_of(LIMITS, 12.0, -3.0), 0.5)

    def test_day_limit_binds(self):
        self.assertAlmostEqual(size_of(LIMITS, 4.0, -6.0), 0.5)

    def test_other_limits_change_the_size(self):
        self.assertAlmostEqual(size_of({"max_mdd_pct": 10, "max_day_loss_pct": 5}, 12.0, -3.0), 10 / 12.0)

    def test_missing_limit_is_an_error(self):
        with self.assertRaises(KeyError):
            size_of({"max_mdd_pct": 6}, 12.0, -3.0)

    def test_zero_mdd_is_an_error(self):
        with self.assertRaises(ValueError):
            size_of(LIMITS, 0, -3.0)

    def test_positive_worst_day_is_an_error(self):
        with self.assertRaises(ValueError):
            size_of(LIMITS, 12.0, 1.0)


class TargetNotionalTests(unittest.TestCase):
    def test_initial_balance(self):
        self.assertAlmostEqual(target_notional_usd(10000, LIMITS, 12.0, -3.0), 5000.0)

    def test_follows_current_balance(self):
        self.assertAlmostEqual(target_notional_usd(9800, LIMITS, 12.0, -3.0), 4900.0)

    def test_zero_balance_is_an_error(self):
        with self.assertRaises(ValueError):
            target_notional_usd(0, LIMITS, 12.0, -3.0)


class OrderPlanTests(unittest.TestCase):
    def test_ftmo_us100_values(self):
        plan = order_plan(100000, LIMITS, 12.0, -3.0, 26900.0, 1.0, 100, 1, 1, 100000)
        self.assertAlmostEqual(plan["notional_usd"], 50000.0)
        self.assertEqual(plan["volume"], 186)
        self.assertAlmostEqual(plan["units"], 1.86)
        self.assertAlmostEqual(plan["order_usd"], 50034.0)

    def test_ftmo_gold_lot_is_100_units(self):
        plan = order_plan(10000, LIMITS, 4.0, -1.0, 4000.0, 1.0, 10000, 100, 100, 1000000000)
        self.assertAlmostEqual(plan["notional_usd"], 15000.0)
        self.assertEqual(plan["volume"], 400)
        self.assertAlmostEqual(plan["units"], 4.0)
        self.assertAlmostEqual(plan["lots"], 0.04)
        self.assertAlmostEqual(plan["order_usd"], 16000.0)

    def test_rounds_up_to_step(self):
        self.assertEqual(order_plan(10000, LIMITS, 12.0, -3.0, 2452.25, 1.0, 100, 10, 10, 5000)["volume"], 210)

    def test_exact_step_is_kept(self):
        self.assertEqual(order_plan(10000, LIMITS, 12.0, -3.0, 2500.0, 1.0, 100, 10, 10, 5000)["volume"], 200)

    def test_size_below_minimum_is_an_error(self):
        with self.assertRaisesRegex(ValueError, "minVolume"):
            order_plan(10000, LIMITS, 12.0, -3.0, 26900.0, 1.0, 100, 100, 100, 7500)

    def test_size_above_maximum_is_an_error(self):
        with self.assertRaisesRegex(ValueError, "maxVolume"):
            order_plan(100000000, LIMITS, 12.0, -3.0, 26900.0, 1.0, 100, 1, 1, 100000)

    def test_price_in_another_currency_is_converted(self):
        usd = order_plan(100000, LIMITS, 12.0, -3.0, 26900.0, 1.0, 100, 1, 1, 100000)
        eur = order_plan(100000, LIMITS, 12.0, -3.0, 24000.0, 1.16, 100, 1, 1, 100000)
        jpy = order_plan(100000, LIMITS, 12.0, -3.0, 50000.0, 0.0065, 100, 1, 1, 100000)
        self.assertEqual((usd["volume"], eur["volume"], jpy["volume"]), (186, 180, 15385))
        self.assertAlmostEqual(eur["order_usd"], 1.80 * 24000.0 * 1.16)

    def test_zero_price_is_an_error(self):
        with self.assertRaises(ValueError):
            order_plan(10000, LIMITS, 12.0, -3.0, 0, 1.0, 100, 10, 10, 5000)


if __name__ == "__main__":
    unittest.main()
