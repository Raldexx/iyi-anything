import sys
sys.stdout.reconfigure(encoding="utf-8")
words = sys.argv[1:]
print(len(words))
for w in words:
    print(w.upper())
