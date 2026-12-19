import ast,unittest,pathlib
class Policy(unittest.TestCase):
 def test_exact(self):
  config=ast.parse(pathlib.Path('../stack/chain/adapter.py').read_text())
  tools=ast.literal_eval(next(s.value for s in config.body if isinstance(s,ast.Assign) and s.targets[0].id=='tools'))
  self.assertEqual(tools,{'stock_read':('GET','/stock'),'weather_read':('GET','/weather'),'stock_flag':('POST','/stock/flag')})
