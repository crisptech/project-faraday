"""
Recognise passwords that guessing tools try first: well-known words and
keyboard runs, including the usual disguises ("P@ssw0rd", "Summer2025!").

A short list of base words plus a few rules catches far more than a long list
of exact passwords, needs no download, and never sends anything anywhere.
"""

_WORDS = frozenset("""
password passwort passwd passcode pass pwd admin administrator root user guest login logon welcome
letmein letmeinn openup access default changeme change master secret private temp temporary test testing
tester demo sample example computer internet server system windows microsoft google facebook apple
samsung android iphone youtube twitter instagram amazon netflix spotify minecraft fortnite roblox pokemon
pikachu charizard mario zelda playstation xbox nintendo gamer gaming killer hunter shadow dragon monster
tiger lion eagle falcon phoenix panther wolf wolves bear bulldog kitty kitten puppy doggy fluffy buddy
bailey ginger pepper smokey tigger snoopy garfield bandit rocky max buster charlie cookie coffee
chocolate cheese banana orange apple cherry peanut butter pizza chicken bacon sugar honey candy
sunshine sunflower flower rainbow butterfly princess prince queen king angel angels heaven jesus christ
jesuschrist blessed faith hope love lovely loveme lover iloveyou iloveu ihateyou forever friend friends
family mother father mommy daddy sister brother baby babygirl babyboy sweetie sweetheart beautiful
gorgeous superman batman spiderman ironman starwars startrek matrix pokemon naruto hellokitty
football soccer baseball basketball hockey tennis golf golfer cricket rugby liverpool arsenal chelsea
barcelona realmadrid juventus lakers yankees cowboys steelers eagles packers ranger rangers redsox
ferrari porsche mustang corvette camaro mercedes toyota honda yamaha harley suzuki nissan
spring summer autumn winter monday tuesday wednesday thursday friday saturday sunday january february
march april may june july august september october november december
michael michelle jennifer jessica ashley amanda daniel david robert thomas matthew andrew joshua
anthony william christopher jonathan nicole hannah samantha elizabeth charlotte sophie emily olivia
jordan taylor morgan austin dallas london paris berlin madrid newyork america canada australia england
france germany brazil mexico india china russia poland
freedom liberty peace power money lucky winner whatever nothing something trustno trustnoone qwerty
qwertz azerty qwertyuiop asdfgh asdfghjkl asdf zxcvbn zxcvbnm zxcv qazwsx qazwsxedc wasd abc abcd
abcde abcdef abcdefg abcdefgh aabbcc xyz ninja samurai pirate wizard magic merlin gandalf hobbit cheater
hacker hello hallo hola bonjour ciao goodbye welcome1 metallica slipknot nirvana blink eminem
guitar music dancer player cowboy soldier marine navy army police doctor nurse teacher student
school college university office company business work home house garden secure security vault bitcoin
crypto wallet blowjob fuckyou fuckoff fuckme asshole bitch pussy
""".split())

_RUNS = ("1234567890", "0987654321", "qwertyuiop", "asdfghjkl", "zxcvbnm", "abcdefghijklmnopqrstuvwxyz",
         "1q2w3e4r5t6y7u8i9o0p", "1qaz2wsx3edc4rfv5tgb6yhn7ujm", "q1w2e3r4t5y6u7i8o9p0", "qazwsxedcrfvtgbyhnujm")
_ALL_RUNS = "\n".join([*_RUNS, *(run[::-1] for run in _RUNS)])
_LEET = str.maketrans({"@": "a", "4": "a", "3": "e", "1": "i", "!": "i", "0": "o", "$": "s", "5": "s", "7": "t"})
_MAX_PADDING = 8  # "Summer" + "2025!!" is a variation; a word followed by 20 random digits is not


def _is_run(text: str) -> bool:
    return text in _ALL_RUNS or len(set(text)) == 1


def is_common(password: str) -> bool:
    low = (password or "").lower()
    if not low:
        return False
    if len(low) >= 4 and _is_run(low):
        return True
    trimmed = low.strip("0123456789!@#$%^&*()_+-=[]{}|;:,.<>?/~`'\"\\ ")
    for text in dict.fromkeys((low, trimmed)):
        for candidate in dict.fromkeys((text, text.translate(_LEET), text.replace("1", "l").translate(_LEET))):
            core = candidate.strip("0123456789!@#$%^&*()_+-=.,? ")
            if len(core) < 3 or len(low) - len(core) > _MAX_PADDING:
                continue
            if core in _WORDS or (len(core) >= 4 and _is_run(core)):
                return True
            half = len(core) // 2
            if len(core) >= 6 and core[:half] == core[half:] and core[:half] in _WORDS:
                return True
    return low.isdigit() and len(low) <= 8
