"""Fixed replies to messages that need no model, such as a greeting or a thank you.

Only a whole message counts: "hello, my pod keeps restarting" is a question. The replies
to one kind of message take turns, so that a second "hello" gets another answer.
"""

import re
import unicodedata
from dataclasses import dataclass
from itertools import chain

from app.services.chatbot.spelling import correct

# Longer messages say more than a greeting.
MAX_CHARS = 120

_APOSTROPHES = re.compile(r"['’`]")
_SEPARATORS = re.compile(r"[\W_]+")
_STRETCHED = re.compile(r"([a-z])\1{2,}")
_SHORT = {
    **dict.fromkeys(("pls", "plz", "plss"), "please"),
    **dict.fromkeys(("wat", "wht", "wut"), "what"),
    **dict.fromkeys(("thx", "thnx", "tnx", "thanx"), "thanks"),
    "hw": "how",
    "r": "are",
    "u": "you",
    "ur": "your",
}


def normalize(text: str) -> str:
    """Lower case, no punctuation, no short forms: "Hw r u??" is "how are you"."""
    text = _APOSTROPHES.sub("", unicodedata.normalize("NFKC", text).lower())
    text = _STRETCHED.sub(r"\1", _SEPARATORS.sub(" ", text))
    return " ".join(_SHORT.get(word, word) for word in text.split())


@dataclass(frozen=True)
class SmallTalk:
    phrases: frozenset[str]
    replies: tuple[str, ...]


def _group(phrases: str, *replies: str) -> SmallTalk:
    return SmallTalk(
        frozenset(normalize(phrase) for phrase in phrases.split("|")), replies
    )


OKAY = "Okay. Ask me whenever you have another question."

ACKNOWLEDGED = _group(
    "ok|okay|okey|k|kk|alright|all right|got it|i see|i understand|understood|noted"
    "|makes sense|fine|cool|nice|great|perfect|awesome|good|very good|sounds good"
    "|no thanks|no thank you|nothing|never mind|nevermind|thats all|that is all",
    OKAY,
)

GROUPS = (
    _group(
        "hello|helo|hellow|hi|hii|hiya|hey|heyy|heya|hello there|hi there|hey there"
        "|hello opsmind|hi opsmind|hey opsmind|yo|howdy|greetings|good morning|morning"
        "|good afternoon|good evening|good day|hola|namaste|anyone there|anybody there"
        "|are you there|you there|salutations|bonjour",
        "Hi! What are you working on? You can describe a problem or paste an error "
        "message.",
        "Hello again! What would you like help with?",
        "I'm still here. If you're not sure where to start, try \"my pod keeps "
        'restarting" or "how do I push my files to GitHub?"',
    ),
    _group(
        "how are you|how are you doing|how r u|how are u|how you doing|hows it going"
        "|how is it going|hows everything|how is everything|how are things|how goes it"
        "|how have you been|howve you been|hows life|how is life|are you well|you ok"
        "|you good|hows your day|how is your day|how do you feel|are you ok"
        "|are you okay|whats up|what is up|sup|wassup",
        "All good here, thanks. What can I help you with?",
        "Still doing fine. How is your project going?",
        "Ready when you are. What should we look at?",
    ),
    _group(
        "thanks|thank you|thank u|thankyou|thx|thnx|tnx|ty|tysm|many thanks"
        "|much obliged|much appreciated|appreciated|appreciate it|i appreciate it"
        "|i appreciate that|i appreciate your help|appreciate the help|cheers"
        "|that helped|that helps|it helped|it worked|that worked|it works|it works now"
        "|that works|well done|good job|great job|nice work|great work|good bot"
        "|very helpful|so helpful|im grateful|i am grateful|im thankful"
        "|thank you kindly|you are great|youre great|you are awesome|youre awesome"
        "|you are the best|youre the best",
        "You're welcome!",
        "Happy to help. Is there anything else?",
        "Anytime.",
    ),
    _group(
        "who are you|who r u|what are you|what is your name|whats your name|your name"
        "|state your name|tell me your name|do you have a name|introduce yourself"
        "|tell me about yourself|what is opsmind|whats opsmind|who is opsmind",
        "I'm OpsMind, the DevOps assistant in OpsForge. I help with Docker, Kubernetes, "
        "GitHub Actions and your OpsForge projects.",
    ),
    _group(
        "help|help me|i need help|can you help|can you help me|what can you do"
        "|what can u do|what do you do|what can i ask|what can i ask you"
        "|what should i ask|how can you help|how can you help me|how can you assist me"
        "|what do you know|what are your capabilities|what are you able to do"
        "|what can you help me with|what can you help with|how do you work"
        "|how can i use you|how do i use you|how do i use opsmind",
        "I can explain errors, logs and config files, and show you how to use OpsForge. "
        "Attach a file, or choose a project so I can look at its saved files and "
        "records. I can't change or deploy anything myself.",
    ),
    _group(
        "what is opsforge|whats opsforge|what does opsforge do|what can opsforge do"
        "|tell me about opsforge|explain opsforge|how does opsforge work",
        "OpsForge writes the files that your app needs to run, such as Dockerfiles, "
        "Kubernetes files and GitHub Actions workflows. It works from your code or from "
        "a description, and it can push the files to your GitHub repository. To start, "
        "select New project.",
    ),
    _group(
        "are you a bot|are you bot|are you a robot|are you ai|are you an ai"
        "|are you human|are you a human|are you a person|are you a real person"
        "|are you real|are you a machine|is this a bot|is this ai"
        "|am i talking to a bot|am i talking to a human|are you chatgpt|are you claude"
        "|are you gemini",
        "I'm an AI assistant, not a person. I can make mistakes, so check important "
        "answers.",
    ),
    _group(
        "who made you|who created you|who built you|who developed you|who designed you"
        "|who trained you|who programmed you|who invented you|who developed opsmind"
        "|whos your creator|who owns you|who is your creator|who is your owner"
        "|who is your developer",
        "I'm part of OpsForge.",
    ),
    _group(
        "tell me a joke|tell a joke|tell me another joke|do you know a joke"
        "|do you know any jokes|do you have any jokes|know any jokes"
        "|say something funny|tell me something funny|make me laugh|how old are you"
        "|what is your age|whats your age|whats your birthday|when is your birthday"
        "|where are you from|where do you live|do you have feelings|do you love me"
        "|i love you|are you single",
        "I'm better with broken deployments than small talk. Do you have one for me?",
    ),
    _group(
        "bye|bye bye|goodbye|good bye|good night|goodnight|see you|see ya"
        "|see you later|see you soon|cya|farewell|take care|have a nice day"
        "|have a good day|thank you bye|thank you goodbye|see you around"
        "|until next time|talk to you later|talk later|i have to go|gotta go",
        "Bye! This conversation is saved, so you can continue it later.",
    ),
    _group(
        "that didnt work|that did not work|it didnt work|it did not work|didnt work"
        "|that doesnt work|it doesnt work|doesnt work|still doesnt work"
        "|it still doesnt work|still not working|its still not working|not working"
        "|its not working|it is not working|this is wrong|thats wrong|that is wrong"
        "|you are wrong|youre wrong|wrong|wrong answer|incorrect|thats incorrect"
        "|that is not correct|thats not correct|thats not right|that is not right"
        "|bad answer|not helpful|that didnt help|that did not help|it didnt help"
        "|that doesnt help|useless|you are useless|youre useless|this is useless"
        "|you are stupid|you dont understand",
        "Sorry about that. What happens now? Paste the exact error or attach the log, "
        "and I'll take another look.",
    ),
    ACKNOWLEDGED,
)

# These only mean something after a question. After one of the fixed replies it is clear.
YES = _group("yes|yeah|yep|yup|ya|yes please|sure|of course|y", "Go ahead. What is it?")
NO = _group("no|nope|nah|not really|not yet|not now|n", OKAY)

FIXED_REPLIES = frozenset(
    reply for group in (*GROUPS, YES, NO) for reply in group.replies
)

# "hi, how are you" or "ok thanks": what follows says what is meant.
LEADS = frozenset(
    "hello hi hey ok okay oh ah wow great perfect nice cool awesome good well no yes "
    "yeah thanks there opsmind ai please so can could you".split()
)
# "thanks a lot for your help" is still only a thank you.
TAILS = frozenset(
    "a again ai all and answer answers bro buddy day dear doing everyone explaining for "
    "friend going guys help helping info information later lot man mate me million much my "
    "now of opsmind please reply response sir so support team that the then there this "
    "time to today too very you your".split()
)


# The words that a misspelled one can stand for.
KNOWN = frozenset(
    word
    for group in (*GROUPS, YES, NO)
    for phrase in group.phrases
    for word in phrase.split()
).union(LEADS, TAILS)


def _starts_with(words: list[str], phrases: frozenset[str]) -> bool:
    """Whether a phrase comes first and only filler comes after it."""
    return any(
        " ".join(words[:end]) in phrases and TAILS.issuperset(words[end:])
        for end in range(1, len(words))
    )


def _find_group(text: str) -> SmallTalk | None:
    messages = [text.split()]
    while messages[-1] and messages[-1][0] in LEADS:
        messages.append(messages[-1][1:])
    exact = (
        group
        for words in messages
        for group in GROUPS
        if " ".join(words) in group.phrases
    )
    with_filler = (
        group
        for words in messages
        for group in GROUPS
        if _starts_with(words, group.phrases)
    )
    return next(chain(exact, with_filler), None)


def _answers_a_question(history: list[dict]) -> bool:
    return bool(history) and history[-1]["answer"].rstrip().endswith("?")


def _next_reply(replies: tuple[str, ...], history: list[dict]) -> str:
    """The first reply, then the others in turn. The first one is not said twice."""
    for turn in reversed(history):
        if turn["answer"] in replies:
            following = replies.index(turn["answer"]) + 1
            return replies[following] if following < len(replies) else replies[-2:][0]
    return replies[0]


def _is_fixed(turn: dict) -> bool:
    return turn["answer"] in FIXED_REPLIES


def without_small_talk(history: list[dict]) -> list[dict]:
    """The turns that may help the model. It tends to repeat whatever it is given."""
    return [turn for turn in history if not _is_fixed(turn)]


def small_talk_reply(question: str, history: list[dict]) -> str | None:
    """The reply to a message that is nothing but small talk, otherwise nothing."""
    if len(question) > MAX_CHARS:
        return None
    text = " ".join(correct(normalize(question).split(), KNOWN))
    if history and _is_fixed(history[-1]):
        for group in (YES, NO):
            if text in group.phrases:
                return group.replies[0]
    elif _answers_a_question(history) and text in ACKNOWLEDGED.phrases:
        # "ok" may agree to what the model asked.
        return None
    group = _find_group(text)
    return _next_reply(group.replies, history) if group else None
