"""What an action takes and the one check that binds it (#5350).

``kinds`` declares the inputs, ``shapes`` holds the one rule per target or tool,
``requirements`` holds what an act needs of the actor or an input, and ``binding`` is the
check ``Action.run()`` calls before the intent event.
"""
