"""Upgrade regression coverage for the retired single-order deployment."""
import tempfile,unittest
from pathlib import Path
import bot

class Migration(unittest.TestCase):
    def test_retains_test_order_and_stop(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'helix.sqlite3'
            db=bot.Store(path)
            pid='helix619-one-live-buy-v1'
            db.new(pid,dict(ticker='OLD',qty=1,one_live=True))
            db.claim(pid,'prior')
            db.put('emergency_stop',True)
            db.con.close()
            new=bot.Store(path)
            self.addCleanup(new.con.close)
            h=bot.Helix(object(),new)
            h.production=True
            h.startup()
            self.assertEqual(new.unknown_ids(),['prior'])
            self.assertTrue(new.get('emergency_stop'))
            self.assertFalse(new.get('armed'))
            self.assertEqual(new.read(pid)[0]['ticker'],'OLD')
            self.assertFalse(new.claim(pid,'repeat'))
