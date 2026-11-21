# Overcooked-AI: environment overview

Overcooked-AI is a research benchmark for cooperative multi-agent play, introduced to study coordination between AI agents and between AI agents and people. It is based on a simplified version of a popular cooking video game. Two chefs share a small kitchen laid out on a grid and must work together to prepare and serve dishes within a fixed time limit.

The kitchen is a rectangular grid. Each cell is either open floor, where a chef can stand, or a fixed feature. Features include counters, which block movement but can hold one item; ingredient dispensers, which provide a fresh ingredient each time a chef interacts with them; dish dispensers, which provide empty plates; pots, in which soups are cooked; and serving windows, where finished soups are delivered for reward.

Each chef occupies one floor cell and faces one of the four cardinal directions. At every time step each chef chooses one action: move north, south, east or west, stay in place, or interact with the cell it is facing. Moving into a blocked cell only turns the chef to face that direction. Two chefs cannot occupy the same cell, and they cannot swap places in a single step.

Interacting does different things depending on what the chef holds and what it faces. An empty-handed chef facing a dispenser picks up the item it provides. A chef holding an item and facing an empty counter puts the item down; an empty-handed chef facing a counter with an item picks it up. A chef holding an ingredient and facing a pot adds the ingredient to the pot. A chef holding an empty plate and facing a pot with a finished soup plates the soup. A chef holding a plated soup and facing the serving window delivers it.

In the standard onion-soup setting, a soup needs three onions. Once the pot holds its ingredients, cooking takes a fixed number of steps. Only a fully cooked soup can be plated. Delivering a soup gives a fixed reward shared by both chefs.

The benchmark ships with a handful of classic layouts. Cramped Room is a small open kitchen where the chefs constantly get in each other's way. Asymmetric Advantages gives each chef easy access to different resources. Coordination Ring forces the chefs to circle around a central block. Forced Coordination separates the chefs with a wall of counters so that ingredients and plates must be passed across. Counter Circuit has a long loop with resources on the outside.

Performance is usually measured as the total reward, or the number of soups delivered, over an episode of a few hundred steps. Because reward is shared, a chef that ignores its partner, blocks a doorway, or duplicates its partner's work will lower the team's score even if its own actions look reasonable in isolation.

The research literature on this benchmark studies, among other things, agents trained with self-play versus agents trained with models of human behavior, the brittleness of policies when paired with unfamiliar partners, and methods for zero-shot coordination with new partners.
