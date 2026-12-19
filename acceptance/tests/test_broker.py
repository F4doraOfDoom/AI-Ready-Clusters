import runpy,types,sys,unittest
from unittest.mock import patch
class Grant(unittest.TestCase):
 def test_lost_role(self):
  c=dict(azp='browser',preferred_username='alice',sub='synthetic',groups=[],exp=200)
  with patch.dict(sys.modules,probe=types.SimpleNamespace(check=lambda *a:c,token=lambda *a:None)):
   broker=runpy.run_path('../stack/chain/broker.py')['Broker']({})
  broker.active['synthetic']=('slot-a',200)
  with self.assertRaises(PermissionError):broker.perform('fixture','renew','stock.flag')
  broker.perform('fixture','revoke','stock.flag')
  self.assertFalse(broker.active)
