# long add(long a, long b), Linux calling convention: a in rdi, b in rsi, result in rax
    .text
    .globl add
add:
    leaq (%rdi,%rsi), %rax
    ret
