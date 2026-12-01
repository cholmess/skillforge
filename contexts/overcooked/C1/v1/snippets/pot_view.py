def pot_view(pot):
    n = int(pot.onions)
    rem = pot.cook_time_remaining          # None unless cooking
    if pot.ready:
        return 'ready', n, 0
    if pot.cooking:
        return 'cooking', n, (rem if rem is not None else 20)
    if n >= 3:
        return 'full', n, 20               # needs an empty-handed INTERACT to start
    return 'fill', n, 99                   # never INTERACT empty-handed here
