; Linux x86-64 NASM standalone demonstration
section .rodata
message: db 'PoI assembly adapter ready', 10
length: equ $-message
section .text
global _start
_start:
 mov rax,1
 mov rdi,1
 lea rsi,[rel message]
 mov rdx,length
 syscall
 mov rax,60
 xor rdi,rdi
 syscall
