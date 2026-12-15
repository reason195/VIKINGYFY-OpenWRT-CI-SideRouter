"""us_failover.sh 行为与结构校验（mock curl，无网络）。"""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "Files/usr/share/buffy/us_failover.sh"
CRON = ROOT / "Files/etc/crontabs/root"

AUTO = "%E7%BE%8E%E5%9B%BD%E8%87%AA%E5%8A%A8"
POLICY = "%E7%BE%8E%E5%9B%BD%E7%AD%96%E7%95%A5"

MOCK_CURL = """#!/bin/sh
printf '%s\n' "$*" >> "$SBX/curl.log"
case "$*" in
*"-X PUT"*) printf '204'; exit 0 ;;
*/group/*delay*) cat "$SBX/delay.json"; exit 0 ;;
*@AUTO@*) cat "$SBX/auto.json"; exit 0 ;;
*@POLICY@*) cat "$SBX/policy.json"; exit 0 ;;
esac
exit 22
""".replace("@AUTO@", AUTO).replace("@POLICY@", POLICY)


@unittest.skipUnless(shutil.which("sh"), "requires a POSIX shell")
class UsFailoverTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.sbx = Path(self.tmp.name)
        (self.sbx / "bin").mkdir()
        (self.sbx / "tmp").mkdir()
        self.sandbox("pidof", "#!/bin/sh\nexit 0\n")
        self.sandbox("uci", "#!/bin/sh\nprintf 'panel-pass\\n'\n")
        self.sandbox("curl", MOCK_CURL.replace("$SBX", self.sbx.as_posix()))
        source = SCRIPT.read_text(encoding="utf-8").replace("/tmp/", self.sbx.as_posix() + "/tmp/")
        (self.sbx / "us_failover.sh").write_text(source, encoding="utf-8")
        self.log = self.sbx / "tmp/us_failover.log"

    def tearDown(self):
        self.tmp.cleanup()

    def sandbox(self, name, text):
        path = self.sbx / "bin" / name
        path.write_text(text, encoding="utf-8")
        path.chmod(0o755)

    def run_script(self, auto_now, auto_all, delay, policy_now=None):
        (self.sbx / "auto.json").write_text(
            '{"now":"%s","all":[%s]}' % (auto_now, ",".join('"%s"' % n for n in auto_all)),
            encoding="utf-8")
        (self.sbx / "delay.json").write_text(delay, encoding="utf-8")
        (self.sbx / "policy.json").write_text(
            '{"now":"%s"}' % (policy_now or auto_now), encoding="utf-8")
        sh = shutil.which("sh")
        wrapper = ('d=$(cd "$(dirname "$1")" && pwd) || exit 1; '
                   'export PATH="$d/bin:$PATH"; exec sh "$d/us_failover.sh"')
        result = subprocess.run([sh, "-c", wrapper, "--", (self.sbx / "us_failover.sh").as_posix()],
                                capture_output=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        log = self.log.read_text(encoding="utf-8") if self.log.exists() else ""
        puts = [l for l in (self.sbx / "curl.log").read_text(encoding="utf-8").splitlines()
                if "-X PUT" in l]
        return log, puts

    def test_dead_node_prefers_backup_or_oracle(self):
        log, puts = self.run_script("[优]US-01", ["[优]US-01", "[优]US-02", "US-Oracle-1"],
                                    '{"[优]US-02":150,"US-Oracle-1":180}', policy_now="美国自动")
        self.assertIn("美国自动: 切换 [优]US-01 -> US-Oracle-1", log)
        self.assertEqual(len(puts), 1)
        self.assertIn('{"name":"US-Oracle-1"}', puts[0])

    def test_zero_delay_counts_as_dead(self):
        log, puts = self.run_script("US-1", ["US-1", "US-2"], '{"US-1":0,"US-2":150}', policy_now="美国自动")
        self.assertIn("美国自动: 切换 US-1 -> US-2", log)

    def test_policy_bracket_node_alive_not_falsely_switched(self):
        log, puts = self.run_script("[优]United States 02",
                                    ["[优]United States 01", "[优]United States 02"],
                                    '{"[优]United States 02":120}',
                                    policy_now="[优]United States 02")
        self.assertNotIn("美国策略", log)
        self.assertEqual(puts, [])

    def test_targets_both_groups(self):
        sh = shutil.which("sh")
        self.assertEqual(subprocess.run([sh, "-n", str(SCRIPT)], capture_output=True).returncode, 0)
        text = SCRIPT.read_text(encoding="utf-8")
        for needle in (AUTO, POLICY, "美国自动", "美国策略", "US-Oracle", "flock -n 9",
                       "https%3A%2F%2Fcp.cloudflare.com%2Fgenerate_204", "expected=204", '"message":'):
            self.assertIn(needle, text)
        self.assertNotIn("www.cp.cloudflare.com", text)

    def test_cron_registered(self):
        self.assertIn("*/2 * * * * /usr/share/buffy/us_failover.sh", CRON.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
