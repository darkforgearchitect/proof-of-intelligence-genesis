operation BellPair() : (Result, Result) {
    use (a, b) = (Qubit(), Qubit());
    H(a);
    CNOT(a, b);
    (MResetZ(a), MResetZ(b))
}

operation Main() : Int {
    mutable equal = 0;
    for _ in 1..10 {
        let (first, second) = BellPair();
        if first == second {
            set equal += 1;
        }
    }
    equal
}
