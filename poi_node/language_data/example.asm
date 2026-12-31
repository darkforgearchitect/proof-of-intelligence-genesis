; long long add(long long a, long long b), Windows calling convention: a in rcx, b in rdx, result in rax
default rel
section .text
global add
add:
    lea rax, [rcx + rdx]
    ret
