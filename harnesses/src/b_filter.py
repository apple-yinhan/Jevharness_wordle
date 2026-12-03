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


def skip(reason):
    return {'skip': {'type': 'choice', 'instructions': reason, 'criteria': {'none': 'no judgment needed'}}}


def run(obs, nodes, memory):
    history = obs['history']
    if not history:
        return {'cand': [], 'prior_state': {'note': 'opening turn'},
                'prior_questions': skip('Opening turn, no prior needed.')}
    words = obs['allowed_guesses'].split()
    cand = [w for w in words if all(score(h['guess'], w) == h['feedback'] for h in history)]
    if len(cand) <= 1 or len(cand) > 255:
        return {'cand': cand, 'prior_state': {'note': 'no prior needed'},
                'prior_questions': skip('No prior needed for this candidate count.')}
    instructions = ('Could this word be the hidden answer of a daily Wordle puzzle? '
                    'Wordle answers are familiar, everyday English five-letter words. They are almost never '
                    'plurals ending in S, past tenses ending in ED, proper nouns, abbreviations, '
                    'slang or obscure, archaic or technical words.')
    questions = {w: {'type': 'noul', 'instructions': instructions + ' Word: ' + w} for w in cand}
    return {'cand': cand,
            'prior_state': {'task': 'Judge how likely each listed five-letter word is to be chosen as a Wordle answer.'},
            'prior_questions': questions}
