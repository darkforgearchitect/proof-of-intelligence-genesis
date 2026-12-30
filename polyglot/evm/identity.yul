object "PoIIdentity" {
 code { datacopy(0, dataoffset("runtime"), datasize("runtime")) return(0, datasize("runtime")) }
 object "runtime" {
  code {
   if iszero(eq(calldatasize(), 32)) { revert(0, 0) }
   calldatacopy(0, 0, 32)
   return(0, 32)
  }
 }
}
