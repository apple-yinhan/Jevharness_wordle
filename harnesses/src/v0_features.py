def score(guess, answer):
    res = ['B', 'B', 'B', 'B', 'B']
    left = {}
    for i in range(5):
        if guess[i] == answer[i]:
            res[i] = 'G'
        else:
            left[answer[i]] = left.get(answer[i], 0) + 1
    for i in range(5):
        if res[i] != 'G' and left.get(guess[i], 0) > 0:
            res[i] = 'Y'
            left[guess[i]] -= 1
    return ''.join(res)


def partition(guess, cand):
    counts = {}
    for a in cand:
        fb = score(guess, a)
        counts[fb] = counts.get(fb, 0) + 1
    return counts


def describe(o, n):
    kind = 'possible answer' if o['is_candidate'] else 'probe word (cannot be the answer)'
    win = ('wins immediately with probability 1/' + str(n)) if o['is_candidate'] else 'cannot win this turn'
    return (o['word'] + ': ' + kind + '; ' + win + '; splits the ' + str(n) +
            ' remaining answers into ' + str(o['groups']) + ' feedback groups; expected answers left after this guess ' +
            str(o['expected_left']) + '; worst case ' + str(o['worst_left']) + ' left')


def run(obs, nodes, memory):
    history = obs['history']
    if not history:
        opener = 'salet'
        return {'default': opener, 'remaining': len(obs['answer_pool']),
                'state': {'turn': 1},
                'questions': {'guess': {'type': 'choice',
                                        'instructions': 'Opening guess.',
                                        'criteria': {opener: 'fixed opening word'}}}}
    cand = [w for w in obs['answer_pool']
            if all(score(h['guess'], w) == h['feedback'] for h in history)]
    n = len(cand)
    guessed = [h['guess'] for h in history]
    pool = list(cand[:300])
    if n > 2:
        freq = {}
        for w in cand:
            for c in set(w):
                freq[c] = freq.get(c, 0) + 1
        def info(w):
            return sum(min(freq.get(c, 0), n - freq.get(c, 0)) for c in set(w))
        probes = sorted(obs['allowed_guesses'].split(), key=lambda w: -info(w))[:40]
        pool = pool + [w for w in probes if w not in pool]
    options = []
    for g in pool:
        if g in guessed:
            continue
        counts = partition(g, cand)
        options.append({'word': g, 'is_candidate': g in cand, 'groups': len(counts),
                        'expected_left': round(sum(v * v for v in counts.values()) / n - (1 / n if g in cand else 0), 2),
                        'worst_left': max(counts.values())})
    options.sort(key=lambda o: (o['expected_left'], not o['is_candidate'], o['worst_left']))
    top = options[:1] if n <= 2 else options[:5]
    lines = [h['guess'] + ' -> ' + h['feedback'] for h in history]
    state = {'turn': obs['turn'], 'turns_left_including_this_one': obs['max_turns'] - len(history),
             'history': lines, 'remaining_possible_answers': n,
             'sample_of_remaining_answers': cand[:12]}
    instructions = ('We are playing Wordle (G = right letter right spot, Y = in word wrong spot, B = not in word). '
                    'Pick the guess that minimises the expected total number of turns to solve the puzzle. '
                    'A possible answer can win right now; a probe word cannot win but may split the remaining answers better. '
                    'With few remaining answers, prefer a possible answer; with many, prefer the guess that leaves the fewest answers. '
                    'Avoid running out of turns.')
    return {'default': top[0]['word'], 'remaining': n,
            'state': state,
            'questions': {'guess': {'type': 'choice', 'instructions': instructions,
                                    'criteria': {o['word']: describe(o, n) for o in top}}}}
