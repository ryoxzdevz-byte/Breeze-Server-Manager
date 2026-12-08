"""
Breeze Shell. Not sure if i need this.
"""

import sys
import os
import code

sys.path.insert(0, os.path.abspath("src"))

import breeze_core  # breeze_core library
import breeze

locals = {name: getattr(breeze_core, name) for name in dir(breeze_core) if not name.startswith("_")}
locals.update({name: getattr(breeze, name) for name in dir(breeze) if not name.startswith("_")})

code.interact(
    banner="Welcome to the Breeze shell!",
    local=locals
)
