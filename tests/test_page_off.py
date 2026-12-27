"""The page's shutdown countdown (offStep in page.html), run in Node with made-up times."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

PAGE = (Path(__file__).parent.parent / "rig" / "page.html").read_text(encoding="utf-8")


@unittest.skipUnless(shutil.which("node"), "Node isn't installed")
class ShutdownCountdown(unittest.TestCase):
    def run_steps(self, steps):
        """steps: (seconds after the tap, did the rig answer). Returns the headline after each."""
        code = PAGE[PAGE.index("const OFF={"):PAGE.index("const offScreen")]
        js = code + """
        let o={at:0,misses:0,quietAt:0,left:null,safe:false,stuck:false};
        console.log(JSON.stringify(%s.map(([t,a])=>{if(!o)return 'normal';o=offStep(o,a,t*1000);return o?offHead(o).h:'normal'})))
        """ % json.dumps(steps)
        return json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)

    def test_normal_shutdown(self):
        heads = self.run_steps([(t, t < 8) for t in range(1, 40)])
        self.assertEqual(heads[8], "Shutting down")          # 9 s: two misses could still be the WiFi
        self.assertEqual(heads[9], "Nearly there")
        self.assertEqual(heads[21], "Nearly there")          # 22 s: 14 s since it went quiet
        self.assertEqual(heads[22], "Safe to unplug")

    def test_never_safe_before_20_seconds(self):
        heads = self.run_steps([(t, False) for t in range(1, 25)])
        self.assertEqual(heads[18], "Nearly there")
        self.assertEqual(heads[19], "Safe to unplug")

    def test_slow_shutdown_waits_from_the_last_answer(self):
        heads = self.run_steps([(t, t < 40) for t in range(1, 60)])
        self.assertEqual(heads[53], "Nearly there")          # 54 s: 14 s since it went quiet
        self.assertEqual(heads[54], "Safe to unplug")

    def test_wifi_drop_starts_the_countdown_again(self):
        heads = self.run_steps([(t, t < 10 or t == 22) for t in range(1, 45)])
        self.assertEqual(heads[20], "Nearly there")
        self.assertEqual(heads[21], "Shutting down")
        self.assertEqual(heads[36], "Nearly there")          # 37 s: 14 s since it went quiet again
        self.assertEqual(heads[37], "Safe to unplug")

    def test_still_answering_after_a_minute(self):
        heads = self.run_steps([(t, True) for t in range(1, 62)])
        self.assertEqual(heads[58], "Shutting down")
        self.assertEqual(heads[59], "It hasn’t shut down")

    def test_phone_asleep_does_not_count_as_shut_down(self):
        self.assertEqual(self.run_steps([(1, True), (50, False), (51, False), (52, False)]),
                         ["Shutting down", "Shutting down", "Shutting down", "Nearly there"])

    def test_back_to_normal_when_switched_on_again(self):
        heads = self.run_steps([(t, False) for t in range(1, 32)] + [(300, False), (301, True)])
        self.assertEqual(heads[-3:], ["Safe to unplug", "Safe to unplug", "normal"])


if __name__ == "__main__":
    unittest.main()
