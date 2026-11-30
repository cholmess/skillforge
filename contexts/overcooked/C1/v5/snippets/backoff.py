def lanes(self, pa, pa_goal=None):               # cells the partner may need next
    out = set(self.hot) | set(self.cut)          # station cells + one-wide cells
    for g in ([pa_goal] if pa_goal else sorted(self.hot)):
        out |= route_cells(self.walk, pa, g)     # unknown goal: every route it could take
    return out


def blocked_move(self, me, pa, pa_goal=None):    # call ONLY when no path exists with pa's cell blocked
    ln = lanes(self, pa, pa_goal)                # self.wait_t = 0 in the constructor
    self.wait_t = self.wait_t + 1 if me not in ln else 0
    if me not in ln:                             # already out of its way
        return None if self.wait_t > 10 else me  # me = STAY here; None = timeout, push on
    return refuge(self.walk, me, pa, ln)         # cell to WALK to now; None = no pocket, push on
