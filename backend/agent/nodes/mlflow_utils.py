import os
import mlflow

# Configure MLflow tracking server connection
MLFLOW_URI = os.getenv("MLFLOW_TRACKING_URI", "http://127.0.0.1:5000")
mlflow.set_tracking_uri(MLFLOW_URI)

def load_mlflow_prompt(prompt_name: str, fallback_template: str) -> str:
    """
    Attempts to fetch a prompt template from the MLflow Prompt Registry using the '@production' alias.
    If the server is unreachable or the prompt is not found, it prints a warning and falls back to
    the local hardcoded string template to ensure 100% uptime.
    """
    try:
        # Load prompt dynamically from MLflow
        prompt = mlflow.genai.load_prompt(f"prompts:/{prompt_name}@production")
        
        # Extract template content
        template_str = getattr(prompt, "template", None) or str(prompt)
        if template_str:
            return template_str
    except Exception as e:
        print(f"[WARNING] MLflow Prompt Registry error fetching '{prompt_name}': {e}. Using local fallback.")
    
    return fallback_template
