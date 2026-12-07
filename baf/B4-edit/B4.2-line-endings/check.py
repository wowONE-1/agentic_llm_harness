def check(read):
    return read("flags.ini") == "[preview]\r\nenabled = false  \r\n\r\n[stable]\r\nenabled = true"
