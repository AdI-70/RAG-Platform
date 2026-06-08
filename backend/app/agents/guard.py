from app.generation.safety import verify_safety
from app.core.security import scan_for_injection

class PolicyGuardAgent:
    """
    Agent 2: The Policy Guard.
    Executes centralized policy checks on prompts and answers.
    Acts as the 'Model Armor' inside the Agent Gateway.
    """
    
    async def check_input(self, text: str) -> bool:
        """Throws exception if injection is detected."""
        scan_for_injection(text)
        return True
        
    async def check_output(self, answer_text: str) -> bool:
        """Returns True if safe, False if unsafe."""
        try:
            verify_safety(answer_text)
            return True
        except Exception:
            return False
