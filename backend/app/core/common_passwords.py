"""The passwords that are tried first. Only those that are long enough to be accepted."""

COMMON_PASSWORDS = frozenset(
    """
    00000000 11111111 12121212 12341234 12344321 123123123 12345678 123456789
    1234567890 123456789a 1234qwer 123qweasd 1q2w3e4r 1q2w3e4r5t 1qaz2wsx 22222222
    55555555 66666666 77777777 87654321 88888888 987654321 99999999 aa123456
    aa12345678 abc12345 abcd1234 abcdefgh admin123 admin1234 administrator alexander
    asdf1234 asdfasdf asdfghjk asdfghjkl baseball basketball butterfly changeme
    changeme123 chocolate computer corvette dragon123 football google123 iloveyou
    iloveyou1 internet jennifer letmein1 letmein123 liverpool master123 mercedes
    michael1 michelle midnight minecraft mustang1 p@ssw0rd p@ssword passw0rd
    password password! password1 password1! password12 password123 password1234
    pokemon1 princess princess1 q1w2e3r4 q1w2e3r4t5 qazwsxedc qwer1234 qwerasdf
    qwerty12 qwerty123 qwerty1234 qwerty12345 qwertyui qwertyuiop samantha secret123
    starwars sunshine sunshine1 superman test1234 testtest trustno1 victoria welcome1
    welcome123 whatever zaq12wsx zxcvbnm1 zxcvbnm123
    """.split()
)
