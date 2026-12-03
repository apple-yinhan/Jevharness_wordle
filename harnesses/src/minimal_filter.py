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


def run(obs, nodes, memory):
    history = obs['history']
    if not history:
        return {'state': {'turn': 1},
                'questions': {'guess': {'type': 'choice', 'instructions': 'Opening guess.',
                                        'criteria': {'salet': 'fixed opening word'}}}}
    cand = [w for w in obs['answer_pool']
            if all(score(h['guess'], w) == h['feedback'] for h in history)]
    options = cand[:255]
    state = {'turn': obs['turn'], 'max_turns': obs['max_turns'],
             'previous_guesses_and_feedback': [h['guess'] + ' -> ' + h['feedback'] for h in history],
             'remaining_possible_answers': len(cand)}
    instructions = ('We are playing Wordle. Feedback per letter: G = correct letter and position, '
                    'Y = letter is in the word but in another position, B = letter is absent (or no copies remain). '
                    'The options are all possible answers consistent with the feedback so far. '
                    'Choose the next guess that solves the puzzle in as few turns as possible.')
    return {'state': state,
            'questions': {'guess': {'type': 'choice', 'instructions': instructions,
                                    'criteria': {w: 'possible answer' for w in options}}}}
