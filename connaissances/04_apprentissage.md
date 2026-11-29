# Apprentissage par renforcement

## Q-learning
Le Q-learning apprend une fonction Q(s, a) qui estime le gain espéré en jouant l'action a dans l'état s puis en suivant la meilleure politique. Mise à jour : Q(s, a) ← Q(s, a) + α [r + γ max Q(s', a') − Q(s, a)], où α est le taux d'apprentissage et γ le facteur d'actualisation.

## Récompenses dans AUSSI
La récompense est clairement définie : +1 pour une victoire, 0 pour une nulle, −1 pour une défaite, donnée à la fin de la partie ; 0 pour les coups intermédiaires. Dans un jeu à somme nulle à tours alternés, la valeur de l'état suivant appartient à l'adversaire : AUSSI utilise la mise à jour négamax r − γ max Q(s', a').

## Auto-apprentissage (self-play)
L'agent apprend en jouant contre lui-même, avec une exploration ε-gloutonne : avec probabilité ε il joue au hasard, sinon le meilleur coup connu. ε décroît de 1 à 0,05 pendant l'entraînement. Au Tic-Tac-Toe, 50 000 parties (environ 4 secondes) suffisent pour ne plus perdre contre un joueur aléatoire et faire match nul contre Minimax parfait.

## Limites du tabulaire
Une table Q ne convient qu'aux petits espaces d'états (5 478 états au Tic-Tac-Toe). Pour le Puissance 4 (environ 4,5 × 10^12 positions), il faudrait approximer Q par un réseau de neurones (Deep Q-Network) ou combiner apprentissage et recherche comme AlphaZero.
