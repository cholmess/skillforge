def stuck_steps(memo, me, partner, pots_sig):
    sig = (me.pos, me.facing, me.held, partner.pos, partner.facing, partner.held, pots_sig)
    memo['n'] = memo.get('n', 0) + 1 if sig == memo.get('sig') else 0
    memo['sig'] = sig
    return memo['n']                       # steps in which nothing at all changed


def sidestep(walk, my_pos, partner_pos, salt, DV):
    opts = [a for a, (dx, dy) in sorted(DV.items())
            if (my_pos[0] + dx, my_pos[1] + dy) in walk
            and (my_pos[0] + dx, my_pos[1] + dy) != partner_pos]
    return opts[salt % len(opts)] if opts else None
