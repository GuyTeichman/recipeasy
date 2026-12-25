@{
    ExcludeRules = @(
        # Scripts run by hand: what they print is for the person at the console, not for a pipeline.
        'PSAvoidUsingWriteHost'
        # Asks for -WhatIf on every function named Start-, which these helpers of a script have no use for.
        'PSUseShouldProcessForStateChangingFunctions'
    )
}
