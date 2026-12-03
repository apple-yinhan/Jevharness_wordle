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


def entropy(ws):
    total = sum(ws)
    if total <= 0:
        return 0.0
    return -sum((x / total) * math.log2(x / total) for x in ws if x > 0)


def describe(o):
    kind = 'possible answer' if o['is_candidate'] else 'probe word (cannot be the answer)'
    return (o['word'] + ': ' + kind + '; estimated chance it is the answer ' + str(o['win_pct']) +
            ' percent; estimated turns still needed after this guess ' + str(o['turns_after']) +
            '; splits the remaining words into ' + str(o['groups']) + ' feedback groups; worst case ' +
            str(o['worst_left']) + ' words left')


def single(word, why):
    return {'guess': {'type': 'choice', 'instructions': why, 'criteria': {word: 'only option'}}}


def run(obs, nodes, memory):
    history = obs['history']
    if not history:
        return {'default': 'tares', 'state': {'turn': 1}, 'questions': single('tares', 'Fixed opening word.')}
    cand = nodes['filter']['cand']
    prior = nodes.get('prior', {})
    weight = {}
    for w in cand:
        a = prior.get(w)
        weight[w] = max(0.001, a['noul']) if isinstance(a, dict) and 'noul' in a else 1.0
    if len(cand) == 1:
        return {'default': cand[0], 'state': {'turn': obs['turn']}, 'questions': single(cand[0], 'Only one word fits.')}
    ranked = sorted(cand, key=lambda w: -weight[w])
    sample = ranked if len(ranked) <= 400 else ranked[::(len(ranked) + 399) // 400]
    total = sum(weight[w] for w in sample)
    pool = ranked[:150]
    if len(cand) > 2:
        freq = {}
        for w in sample:
            for c in set(w):
                freq[c] = freq.get(c, 0) + weight[w]
        def info(w):
            return sum(min(freq.get(c, 0), total - freq.get(c, 0)) for c in set(w))
        guessed = [h['guess'] for h in history]
        probes = sorted(obs['allowed_guesses'].split(), key=lambda w: -info(w))[:40]
        pool = pool + [w for w in probes if w not in pool and w not in guessed]
    in_cand = set(cand)
    options = []
    for g in pool:
        buckets = {}
        for a in sample:
            fb = score(g, a)
            if fb not in buckets:
                buckets[fb] = []
            buckets[fb].append(weight[a])
        cost = 0.0
        for fb, ws in buckets.items():
            if fb == 'GGGGG':
                continue
            cost += (sum(ws) / total) * (1 + 0.5 * entropy(ws))
        options.append({'word': g, 'is_candidate': g in in_cand,
                        'win_pct': round(100 * weight[g] / sum(weight[w] for w in cand), 1) if g in in_cand else 0.0,
                        'turns_after': round(cost, 2), 'groups': len(buckets),
                        'worst_left': max(len(ws) for ws in buckets.values())})
    options.sort(key=lambda o: (o['turns_after'], -o['win_pct']))
    top = options[:5]
    instructions = ('We are playing Wordle (G = right letter right spot, Y = in the word but elsewhere, '
                    'B = not in the word). We do not know the official answer list; any legal word fits the feedback, '
                    'but real Wordle answers are familiar everyday words. Pick the guess that minimises the expected '
                    'total number of turns. A possible answer can win now; a probe word cannot win but can split the '
                    'remaining words better. Prefer familiar words when the numbers are close. Avoid running out of turns.')
    state = {'turn': obs['turn'], 'turns_left_including_this_one': obs['max_turns'] - len(history),
             'history': [h['guess'] + ' -> ' + h['feedback'] for h in history],
             'words_fitting_feedback': len(cand), 'most_likely_answers': ranked[:12]}
    return {'default': top[0]['word'], 'state': state,
            'questions': {'guess': {'type': 'choice', 'instructions': instructions,
                                    'criteria': {o['word']: describe(o) for o in top}}}}
