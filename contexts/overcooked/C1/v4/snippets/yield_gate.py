def yield_cell(self, me, pa, my_goal, pa_goal):
    if self.yield_t < 0:                    # cooldown after a timeout: push on
        self.yield_t += 1
        return None
    if not head_on(self.walk, me, my_goal, pa, pa_goal or pa):
        self.yield_t = 0                    # it has passed or turned away: go
        return None
    self.yield_t += 1
    if self.yield_t > 12:                   # it is not coming after all
        self.yield_t = -6
        return None
    avoid = self.hot | route_cells(self.walk, pa, pa_goal or pa)
    return refuge(self.walk, me, pa, avoid)   # walk here and STAY; None = nowhere to go, proceed
