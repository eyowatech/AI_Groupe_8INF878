# Heuristiques

## Heuristique admissible
Une heuristique h est admissible si elle ne surestime jamais le coût réel restant jusqu'au but : h(n) ≤ h*(n) pour tout nœud n. Avec une heuristique admissible, A* en Tree-Search renvoie une solution optimale.

## Heuristique consistante (monotone)
Une heuristique est consistante si, pour tout arc n → n' de coût c, h(n) ≤ c + h(n'), et h(but) = 0. Toute heuristique consistante est admissible. Avec une heuristique consistante, f ne décroît jamais le long d'un chemin et A* en Graph-Search n'a jamais besoin de rouvrir un état.

## Distance de Manhattan
Pour le taquin (N-Puzzle) et les labyrinthes à 4 directions, la distance de Manhattan additionne les écarts horizontaux et verticaux. Elle est admissible et consistante car chaque coup déplace une seule tuile d'une seule case. Les conflits linéaires ajoutent 2 coups par paire de tuiles inversées sur leur ligne ou colonne cible, ce qui reste admissible et domine Manhattan.

## Distance à vol d'oiseau
Pour la navigation entre villes, la distance orthodromique (vol d'oiseau) est admissible car aucune route n'est plus courte que la ligne droite ; elle est consistante par l'inégalité triangulaire. La doubler (vol_oiseau_x2) donne une heuristique NON admissible : A* devient plus rapide mais peut rater l'itinéraire optimal.

## Vérification empirique
La commande `python -m aussi check` (ou l'outil verifier_heuristique de l'assistant) teste la consistance sur tous les arcs de l'espace d'états, ou sur un échantillon, et l'admissibilité le long d'un chemin optimal calculé par UCS. Une heuristique fautive est ainsi détectée immédiatement.

## Dominance
Si h2(n) ≥ h1(n) pour tout n et que les deux sont admissibles, h2 domine h1 : A* avec h2 ne développe jamais plus de nœuds qu'avec h1. Une heuristique parfaite (h = h*) ne fait développer que les nœuds du chemin optimal, comme la distance exacte des Tours de Hanoï.
