import ast
import unittest
from pathlib import Path

class RankAliasTests(unittest.TestCase):
    def test_unique_aliases_and_existing_commands(self):
        tree = ast.parse((Path(__file__).resolve().parents[1]/"main.py").read_text())
        commands = {}
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.AsyncFunctionDef, ast.FunctionDef)):
                continue
            for call in fn.decorator_list:
                if not isinstance(call,ast.Call) or not isinstance(call.func,ast.Attribute) or call.func.attr!="command":
                    continue
                if not call.args or not isinstance(call.args[0],ast.Constant):
                    continue
                name=call.args[0].value
                if not isinstance(name,str):
                    continue
                aliases=next((ast.literal_eval(k.value) for k in call.keywords if k.arg=="alias"),set())
                for value in [name,*aliases]:
                    self.assertNotIn(value,commands)
                    commands[value]=name
        for alias, canonical in {"poke榜":"poke排行","poke日榜":"poke排行","poke总榜":"poke总排行","poke周榜":"poke周排行","poke本周排行":"poke周排行","poke周总榜":"poke周总排行","poke周群榜":"poke周群排行","poke历史榜":"poke历史排行","poke累计总排行":"poke历史总排行","poke群榜":"poke群排行","poke历史群榜":"poke历史群排行"}.items():
            self.assertEqual(commands[alias],canonical)
