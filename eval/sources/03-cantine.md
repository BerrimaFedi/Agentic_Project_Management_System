# Réservation de la cantine scolaire
Document inventé pour ce projet.

## 1 Contexte
La commune de Valbrune gère 5 écoles et sert 620 repas par jour. Les parents réservent aujourd'hui avec un formulaire papier. Environ 12 % des repas préparés sont jetés.

## 2 Utilisateurs
- Parent : réserve les repas de ses enfants.
- Agent de cantine : pointe les enfants présents.
- Responsable : établit les menus et suit les commandes.

## 3 Fonctions
### 3.1 Réservations
Le parent réserve ou annule un repas pour chaque enfant jusqu'à la veille à 10 heures. Il peut réserver pour une semaine complète.

### 3.2 Régimes et allergies
Le parent déclare les allergies de son enfant. L'agent voit une alerte lorsqu'un enfant allergique est servi.

### 3.3 Pointage
L'agent pointe les présences sur une tablette. Un enfant présent sans réservation reçoit un repas, facturé avec une majoration.

### 3.4 Menus
Le responsable publie les menus au moins 7 jours à l'avance.

### 3.5 Facturation
Une facture est produite chaque mois pour chaque famille.

## 4 Tarifs
| Quotient familial | Prix du repas |
|---|---|
| Moins de 600 | 1,20 EUR |
| De 600 à 1200 | 2,90 EUR |
| Plus de 1200 | 4,50 EUR |

## 5 Exigences et contraintes
- Les données de santé des enfants sont protégées conformément au RGPD.
- L'application doit être simple à utiliser et accessible aux personnes handicapées.
- La mise en service est prévue pour la rentrée de septembre.
- Le paiement en ligne n'est pas prévu dans cette version.
