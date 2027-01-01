object "Echo" {
  code {
    datacopy(0, dataoffset("runtime"), datasize("runtime"))
    return(0, datasize("runtime"))
  }
  object "runtime" {
    code {
      // Return the one 32-byte word that was sent; revert on any other length.
      if iszero(eq(calldatasize(), 32)) { revert(0, 0) }
      calldatacopy(0, 0, 32)
      return(0, 32)
    }
  }
}
