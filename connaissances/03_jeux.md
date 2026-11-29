# Jeux à deux joueurs

## Minimax
Minimax calcule la valeur d'une position en supposant que les deux joueurs jouent parfaitement : le joueur MAX choisit le coup de valeur maximale, l'adversaire MIN le coup de valeur minimale. Dans les jeux à somme nulle, on l'écrit sous forme négamax. Sa complexité est O(b^m) pour un arbre de profondeur m.

## Élagage alpha-bêta
L'élagage alpha-bêta coupe les branches qui ne peuvent pas modifier la décision : alpha est la meilleure valeur garantie pour MAX, bêta pour MIN. Il renvoie exactement la même décision que Minimax. Avec un ordre parfait des coups, il ramène la complexité à environ O(b^(m/2)), ce qui double la profondeur atteignable. AUSSI ordonne les coups du centre vers les bords au Puissance 4 et les coins d'abord à Othello.

## Approfondissement itératif
Minimax à approfondissement itératif refait la recherche à la profondeur 1, 2, 3... jusqu'à la limite de temps et joue le coup de la dernière profondeur terminée. Le surcoût est faible car la dernière itération domine le total, et on dispose toujours d'un coup valable.

## Fonction d'évaluation
Quand l'arbre ne peut pas être exploré jusqu'aux positions terminales, une fonction d'évaluation estime une position non terminale dans [-1, 1]. Au Puissance 4, AUSSI compte les fenêtres de 4 cases encore gagnables pondérées par le nombre de pions, plus un bonus pour la colonne centrale. À Othello, l'évaluation positionnelle valorise les coins et la mobilité.

## MCTS (Monte Carlo Tree Search, UCT)
MCTS construit un arbre en répétant quatre phases : sélection (UCB1 : Q + c·√(ln N / n)), expansion, simulation aléatoire jusqu'à la fin de la partie, et rétropropagation du résultat. Il n'a besoin d'aucune fonction d'évaluation. Le coup joué est le plus visité. La constante c règle le compromis exploration / exploitation, √2 par défaut.

## Nim et jeu inconnu
Nim sert de jeu « inconnu » : il ne fournit aucune évaluation. Minimax y joue parfaitement et MCTS correctement sans modification des moteurs. La théorie de Bouton donne la réponse exacte : le joueur au trait gagne si et seulement si le XOR des tailles des tas est non nul.

## Othello
Othello (Reversi) a été ajouté au projet final : un coup pose un pion qui encadre une ligne de pions adverses, qui sont retournés. Sans coup légal on passe. Il valide la généralité du contrat Game : coups multiples, passes et nombre de coups légaux variable, sans aucune modification de Minimax ni de MCTS.
