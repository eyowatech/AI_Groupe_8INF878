"""Tests du projet final : orchestrateur neurosymbolique, outils, mémoire, Excel, RAG, RL, nouveaux problèmes."""

import os
import tempfile
import unittest

os.environ["AUSSI_HOME"] = tempfile.mkdtemp(prefix="aussi_test_")
os.environ["AUSSI_FILES"] = tempfile.mkdtemp(prefix="aussi_files_")
os.environ["AUSSI_LLM"] = "aucun"

from aussi import api, game_api  # noqa: E402
from aussi.agent import excel_tools, nlu_neural, nlu_rules, rag  # noqa: E402
from aussi.agent.memory import UserMemory  # noqa: E402
from aussi.agent.orchestrator import Orchestrator  # noqa: E402
from aussi.agent.tools import Invalid, NeedInfo, validate  # noqa: E402
from aussi.core.rl import QLearner  # noqa: E402
from aussi.games.nim import Nim  # noqa: E402
from aussi.games.othello import Othello  # noqa: E402
from aussi.games.tictactoe import TicTacToe  # noqa: E402


HAS_EXCEL = excel_tools.available()


def setUpModule():
    if HAS_EXCEL:
        excel_tools.create_examples()
    # petit MLP pour garder les tests rapides (le vrai modèle est entraîné au premier usage)
    if nlu_neural.available():
        nlu_neural._MODEL = nlu_neural.train(save=False, epochs=10, per_template=5)


class TestNouveauxProblemes(unittest.TestCase):
    def test_hanoi_optimal_2n_moins_1(self):
        for n in (3, 5):
            for h in ("hors_cible", "distance_exacte", "zero"):
                r = api.solve({"problem": "hanoi", "params": {"disks": n}, "heuristic": h})
                self.assertEqual(r["cost"], 2 ** n - 1)

    def test_hanoi_heuristique_exacte_ne_developpe_que_le_chemin(self):
        r = api.solve({"problem": "hanoi", "params": {"disks": 6}, "heuristic": "distance_exacte"})
        self.assertEqual(r["stats"]["expanded"], 63)

    def test_hanoi_verification_heuristiques(self):
        ok = api.check({"problem": "hanoi", "params": {"disks": 4}, "heuristic": "hors_cible"})
        self.assertTrue(ok["consistante"])
        bad = api.check({"problem": "hanoi", "params": {"disks": 4}, "heuristic": "plus_grand_mal_place"})
        self.assertFalse(bad["consistante"])
        self.assertTrue(bad["admissible_sur_chemin_optimal"])

    def test_equation_fractions_de_x(self):
        self.assertEqual(api.solve({"problem": "equation", "params": {"equation": "x/4 - 1 = 2"}})["final"], "x = 12")

    def test_othello_regles(self):
        g = Othello(6)
        s = g.initial_state()
        self.assertEqual(len(g.actions(s)), 4)
        s2 = g.result(s, g.actions(s)[0])
        self.assertEqual(s2.cells.count("N"), 4)
        self.assertEqual(s2.cells.count("B"), 1)

    def test_othello_joue_par_les_deux_moteurs(self):
        r = game_api.play({"game": "othello", "params": {"size": 4}, "first": "minimax:temps=0.05", "second": "mcts:sims=30,graine=1"})
        self.assertIn(r["issue"], ("Noir gagne", "Blanc gagne", "partie nulle"))


class TestApprentissage(unittest.TestCase):
    def test_qlearning_nim_retrouve_la_theorie_de_bouton(self):
        game = Nim((3, 4, 5))
        learner = QLearner(seed=1)
        rep = learner.train(game, 15000)
        self.assertGreater(rep.states, 100)
        # coup gagnant = celui qui laisse un XOR nul (Bouton, 1901) ; jamais enseigné à l'agent
        s = game.result(game.initial_state(), learner.best_action(game, game.initial_state()))
        x = 0
        for p in s.piles:
            x ^= p
        self.assertEqual(x, 0)

    def test_qlearning_morpion_progresse(self):
        learner = QLearner(seed=0)
        rep = learner.train(TicTacToe(), 8000, eval_every=4000, eval_games=100)
        self.assertLess(rep.curve[-1]["defaites"], rep.curve[0]["defaites"])

    def test_agent_qlearning_coup_legal(self):
        r = game_api.decide({"game": "nim", "params": {"piles": "1 2"}, "agent": "qlearning:episodes=2000"})
        self.assertIn(r["decision"]["action_str"], game_api.state({"game": "nim", "params": {"piles": "1 2"}})["coups_legaux"])


class TestComprehensionSymbolique(unittest.TestCase):
    def test_villes_avec_fautes_et_sens(self):
        t = nlu_rules.norm("comment aller a montreall en partant de chicoutimy")
        self.assertEqual(nlu_rules.extract_route(t), {"start": "Chicoutimi", "goal": "Montréal"})

    def test_equation_et_nombres(self):
        self.assertEqual(nlu_rules.extract_equation("résous 5x − 7 = 2x + 8 stp"), "5x - 7 = 2x + 8")
        self.assertEqual(nlu_rules.extract_arith(nlu_rules.norm("avec 3 3 8 8 fais 24")), {"numbers": "3 3 8 8", "target": 24})

    def test_agents_et_coups(self):
        t = nlu_rules.norm("minimax contre mcts pendant 2 secondes")
        self.assertEqual(nlu_rules.extract_agents(t), ["minimax:temps=2", "mcts:temps=2"])
        self.assertEqual(nlu_rules.extract_move("je joue en c4", "othello"), "c4")
        self.assertEqual(nlu_rules.extract_move("colonne 5", "puissance4"), "5")


class TestValidationSymbolique(unittest.TestCase):
    def setUp(self):
        self.ctx = Orchestrator(llm=None, use_neural=False).session("v", "v")

    def test_ville_inconnue_refusee(self):
        with self.assertRaises(Invalid):
            validate("resoudre", {"problem": "navigation", "params": {"start": "Toronto", "goal": "Québec"}}, self.ctx)

    def test_ville_mal_orthographiee_reparee(self):
        a = validate("resoudre", {"problem": "navigation", "params": {"start": "sherbrook", "goal": "quebec"}}, self.ctx)
        self.assertEqual(a["params"], {"start": "Sherbrooke", "goal": "Québec"})

    def test_information_manquante(self):
        with self.assertRaises(NeedInfo):
            validate("resoudre", {"problem": "navigation", "params": {"goal": "Gaspé"}}, self.ctx)

    def test_combinaison_incoherente_refusee(self):
        with self.assertRaises(Invalid):
            validate("rl_entrainer", {"game": "puissance4"}, self.ctx)
        with self.assertRaises(Invalid):
            validate("resoudre", {"problem": "npuzzle", "params": {"tiles": "1 2 3 4 5 6 7 8 8"}}, self.ctx)

    def test_outil_hors_liste_blanche(self):
        with self.assertRaises(Invalid):
            validate("rm_rf", {}, self.ctx)


class TestNeuronal(unittest.TestCase):
    @unittest.skipUnless(nlu_neural.available(), "numpy absent")
    def test_mlp_apprend_les_intentions(self):
        acc = nlu_neural._MODEL.accuracy(nlu_neural.corpus(seed=7, per_template=1))
        self.assertGreater(acc["intention"], 0.8)
        self.assertGreater(acc["domaine"], 0.8)

    @unittest.skipUnless(nlu_neural.available(), "numpy absent")
    def test_fusion_neurosymbolique(self):
        r = Orchestrator(llm=None).handle("trouve le chemin de Québec à Gaspé", "n", "n")
        self.assertEqual(r["decision"]["source"], "fusion")
        self.assertEqual(r["decision"]["intention"], "resoudre")


class TestOrchestrateur(unittest.TestCase):
    """Composante symbolique seule : comportement déterministe (le MLP de test est volontairement minuscule)."""

    def setUp(self):
        self.o = Orchestrator(llm=None, use_neural=False)

    def ask(self, msg, sid="t"):
        return self.o.handle(msg, sid, "testeur")

    def test_navigation_puis_suivi(self):
        r = self.ask("Trouve le chemin le plus court de Chicoutimi à Sherbrooke")
        self.assertEqual(r["statut"], "ok")
        self.assertEqual(r["decision"]["arguments"]["params"], {"start": "Chicoutimi", "goal": "Sherbrooke"})
        r2 = self.ask("et avec BFS ?")
        self.assertEqual(r2["decision"]["source"], "contexte")
        self.assertEqual(r2["decision"]["arguments"]["strategy"], "bfs")

    def test_clarification_sur_plusieurs_tours(self):
        r = self.ask("je veux aller à Gaspé", "c")
        self.assertEqual(r["statut"], "clarification")
        r2 = self.ask("Québec", "c")
        self.assertEqual(r2["statut"], "ok")
        self.assertEqual(r2["cards"][0]["cost"], api.solve({"problem": "navigation", "params": {"start": "Québec", "goal": "Gaspé"}})["cost"])

    @unittest.skipUnless(HAS_EXCEL, "openpyxl absent")
    def test_plan_multi_etapes(self):
        r = self.ask("résous le taquin moyen puis exporte ça dans excel", "m")
        self.assertEqual(r["statut"], "ok")
        self.assertEqual([c["type"] for c in r["cards"]], ["solution", "file"])

    def test_partie_interactive_et_coup_illegal(self):
        self.ask("joue au morpion contre moi", "g")
        r = self.ask("5", "g")
        self.assertEqual(r["decision"]["intention"], "partie_jouer")
        r2 = self.ask("5", "g")
        self.assertEqual(r2["statut"], "erreur")

    def test_confirmation_avant_effacement(self):
        self.ask("je m'appelle Ada", "mem")
        r = self.ask("oublie tout", "mem")
        self.assertEqual(r["statut"], "confirmation")
        self.ask("non", "mem")
        self.assertEqual(self.o.session("mem").memory.name, "Ada")
        self.ask("oublie tout", "mem")
        self.ask("oui", "mem")
        self.assertIsNone(self.o.session("mem").memory.name)

    def test_nouvelle_demande_pendant_une_confirmation(self):
        self.ask("je m'appelle Ada", "mem2")
        self.assertEqual(self.ask("oublie tout", "mem2")["statut"], "confirmation")
        r = self.ask("résous 5x - 7 = 2x + 8", "mem2")
        self.assertEqual(r["decision"]["intention"], "resoudre")
        self.assertEqual(self.o.session("mem2").memory.name, "Ada")

    @unittest.skipUnless(HAS_EXCEL, "openpyxl absent")
    def test_excel_itineraires(self):
        r = self.ask("calcule les itinéraires du fichier livraisons.xlsx", "x")
        self.assertEqual(r["statut"], "ok")
        self.assertGreater(r["cards"][0]["distance_totale_km"], 1000)

    def test_hors_domaine_sans_action(self):
        r = self.ask("réserve-moi un vol pour Paris", "h")
        self.assertNotIn(r["decision"].get("outil"), ("resoudre", "partie_demarrer", "excel_calculer"))

    def test_garde_fou_longueur(self):
        self.assertEqual(self.ask("a" * 5000)["statut"], "refuse")


class TestMemoireEtRAG(unittest.TestCase):
    def test_memoire_persistante(self):
        m = UserMemory("persist")
        m.set_pref("strategie", "ucs")
        self.assertEqual(UserMemory("persist").pref("strategie"), "ucs")

    def test_rag_cite_ses_sources(self):
        r = rag.answer({"question": "Qu'est-ce que l'élagage alpha-bêta ?"})
        self.assertTrue(r["sources"])
        self.assertIn("[1]", r["reponse"])

    def test_rag_refuse_d_inventer(self):
        self.assertEqual(rag.answer({"question": "recette des crêpes bretonnes"})["sources"], [])


@unittest.skipUnless(HAS_EXCEL, "openpyxl absent")
class TestExcel(unittest.TestCase):
    def test_calcul_groupe(self):
        r = excel_tools.compute({"fichier": "ventes", "operation": "somme", "colonne": "quantite", "par": "region"})
        self.assertEqual(set(r["resultat"]), {"Saguenay", "Québec", "Montréal"})

    def test_expression_sure(self):
        with self.assertRaises(ValueError):
            excel_tools.add_column({"fichier": "ventes", "expression": "__import__('os').system('ls')"})

    def test_bac_a_sable(self):
        with self.assertRaises(FileNotFoundError):
            excel_tools.resolve("../../etc/passwd")


if __name__ == "__main__":
    unittest.main()
