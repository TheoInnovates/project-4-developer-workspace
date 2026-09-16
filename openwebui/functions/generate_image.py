"""
title: Generate Image
author: @G30
author_url: https://openwebui.com/u/g30
funding_url: https://github.com/open-webui
version: 0.2.2-owui011
license: MIT
required_open_webui_version: 0.6.43
icon_url: data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIGZpbGw9Im5vbmUiIHZpZXdCb3g9IjAgMCAyNCAyNCIgc3Ryb2tlLXdpZHRoPSIyLjMiIHN0cm9rZT0iY3VycmVudENvbG9yIj48cGF0aCBzdHJva2UtbGluZWNhcD0icm91bmQiIHN0cm9rZS1saW5lam9pbj0icm91bmQiIGQ9Im0yLjI1IDE1Ljc1IDUuMTU5LTUuMTU5YTIuMjUgMi4yNSAwIDAgMSAzLjE4MiAwbDUuMTU5IDUuMTU5bS0xLjUtMS41IDEuNDA5LTEuNDA5YTIuMjUgMi4yNSAwIDAgMSAzLjE4MiAwbDIuOTA5IDIuOTA5bS0xOCAzLjc1aDE2LjVhMS41IDEuNSAwIDAgMCAxLjUtMS41VjZhMS41IDEuNSAwIDAgMC0xLjUtMS41SDMuNzVBMS41IDEuNSAwIDAgMCAyLjI1IDZ2MTJhMS41IDEuNSAwIDAgMCAxLjUgMS41Wm0xMC41LTExLjI1aC4wMDh2LjAwOGgtLjAwOFY4LjI1Wm0uMzc1IDBhLjM3NS4zNzUgMCAxIDEtLjc1IDAgLjM3NS4zNzUgMCAwIDEgLjc1IDBaIiAvPjwvc3ZnPg==
"""

import asyncio
import re
import json
from pydantic import BaseModel, Field
from typing import Optional, Union, List, Dict, Any
from starlette.requests import Request


from open_webui.routers.images import image_generations, CreateImageForm
from open_webui.routers.tasks import generate_image_prompt
from open_webui.models.users import Users, UserModel


def coerce_int(value, default, field_name):
    """Coerce a value to integer, handling string inputs from LLMs."""
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError:
            return default
    return default


def validate_image_size(size: str) -> bool:
    """Validate image size format (e.g., 512x512)."""
    if not size:
        return False
    pattern = r"^\d+x\d+$"
    return bool(re.match(pattern, size))


def get_task_model_id(
    default_model_id: str, task_model: str, task_model_external: str, models
) -> str:
    """Determine the appropriate task model ID based on connection type."""
    task_model_id = default_model_id
    if models.get(task_model_id, {}).get("connection_type") == "local":
        if task_model and task_model in models:
            task_model_id = task_model
    else:
        if task_model_external and task_model_external in models:
            task_model_id = task_model_external
    return task_model_id


async def enhance_prompt(
    request: Request, prompt: str, user: UserModel, model: dict = None
) -> str:
    """Apply image prompt generation enhancement if enabled."""
    # PATCHED for OpenWebUI 0.11.x (upstream targets 0.6.43). 0.11 reshaped
    # config from a blob on the app state into per-key rows (migration
    # 3ff2c63645b8_reshape_config_to_per_key_rows), so the old attribute access
    # raised "'State' object has no attribute 'config'". Read via the same
    # accessor the core routers now use. app.state.MODELS is unchanged.
    from open_webui.routers.tasks import get_config_values

    _cfg = await get_config_values(
        {
            "ENABLE_IMAGE_PROMPT_GENERATION": "image_generation.prompt.enable",
            "TASK_MODEL": "task.model.default",
        }
    )

    if not _cfg.get("ENABLE_IMAGE_PROMPT_GENERATION"):
        return prompt

    # Get a valid model ID for the prompt generation
    model_id = ""
    if model and isinstance(model, dict):
        model_id = model.get("id", "")
    elif _cfg.get("TASK_MODEL"):
        model_id = _cfg["TASK_MODEL"]

    # Try to find any available model if no specific model is set
    if not model_id or model_id not in request.app.state.MODELS:
        models = request.app.state.MODELS
        if models:
            # Use the first available model
            model_id = next(iter(models.keys()))

    if not model_id or model_id not in request.app.state.MODELS:
        print(f"Prompt enhancement skipped: No valid model found")
        return prompt

    try:
        result = await generate_image_prompt(
            request,
            {"model": model_id, "messages": [{"role": "user", "content": prompt}]},
            user,
        )

        if isinstance(result, dict) and "choices" in result:
            enhanced = result["choices"][0]["message"]["content"]
            # Extract JSON if needed
            try:
                bracket_start = enhanced.find("{")
                bracket_end = enhanced.rfind("}") + 1
                if bracket_start != -1 and bracket_end != -1:
                    response = json.loads(enhanced[bracket_start:bracket_end])
                    return response.get("prompt", prompt)
            except:
                pass
            return enhanced
    except Exception as e:
        print(f"Prompt enhancement failed: {e}")
    return prompt


class Action:
    class Valves(BaseModel):
        priority: int = Field(
            default=0,
            description="Priority level for button sorting in the UI (lower numbers appear first).",
        )
        enable_inline_progress: bool = Field(
            default=True,
            description="Show progress status (e.g. 'Generating...') directly in the chat message instead of just a toast.",
        )
        emit_status_events: bool = Field(
            default=False,
            description="Enable or disable the global status toast notifications (top of screen).",
        )
        emit_images_incrementally: bool = Field(
            default=True,
            description="Emit images one by one as they complete instead of waiting for all to finish.",
        )
        display_images_above_text: bool = Field(
            default=False,
            description="If True, displays the generated images ABOVE the text content. If False, appends them to the bottom.",
        )
        replace_response: bool = Field(
            default=False,
            description="If True, removes OLD images and adds NEW images (keeping the text). Useful for 're-rolling'.",
        )
        image_count: int = Field(
            default=1, description="Number of images to generate (n)."
        )
        image_size: str = Field(
            default="1024x1024", description="Image dimensions (e.g. 512x512)."
        )
        image_steps: int = Field(
            default=20, description="Number of denoising steps (e.g. 20)."
        )
        bulk_image_steps: int = Field(
            default=10,
            description="Steps to use when generating multiple images (if count > 1).",
        )

    class UserValves(BaseModel):
        enable_inline_progress: bool = Field(
            default=True,
            description="Show progress status (e.g. 'Generating...') directly in the chat message instead of just a toast.",
        )
        emit_status_events: bool = Field(
            default=False,
            description="Enable or disable the global status toast notifications (top of screen).",
        )
        emit_images_incrementally: bool = Field(
            default=True,
            description="Emit images one by one as they complete instead of waiting for all to finish.",
        )
        display_images_above_text: bool = Field(
            default=False,
            description="If True, displays the generated images ABOVE the text content. If False, appends them to the bottom.",
        )
        replace_response: bool = Field(
            default=False,
            description="If True, removes OLD images and adds NEW images (keeping the text). Useful for 're-rolling'.",
        )
        respect_image_prompt_generation: bool = Field(
            default=True,
            description="When enabled, checks the global 'Image Prompt Generation' setting and applies prompt enhancement if enabled.",
        )
        image_count: int = Field(
            default=1, description="Number of images to generate (n)."
        )
        image_size: str = Field(
            default="1024x1024", description="Image dimensions (e.g. 512x512)."
        )
        image_steps: int = Field(
            default=20, description="Number of denoising steps (e.g. 20)."
        )
        bulk_image_steps: int = Field(
            default=10,
            description="Steps to use when generating multiple images (if count > 1).",
        )

    def __init__(self):
        self.valves = self.Valves()

    async def action(
        self,
        body: dict,
        __user__=None,
        __event_emitter__=None,
        __event_call__=None,
        __request__=None,
        __model__=None,
        __metadata__=None,
    ) -> Optional[dict]:

        valves = self.valves
        if __user__ and "valves" in __user__ and __user__["valves"]:
            if isinstance(__user__["valves"], dict):
                valves = self.UserValves(**__user__["valves"])
            else:
                valves = __user__["valves"]

        # --- Parameter Coercion ---
        # Coerce parameters from LLM tool calls (may come as strings)
        image_count = coerce_int(valves.image_count, 1, "image_count")
        image_steps = coerce_int(valves.image_steps, 20, "image_steps")
        bulk_image_steps = coerce_int(valves.bulk_image_steps, 10, "bulk_image_steps")

        # --- Detect Function Calling Mode ---
        # In "native" mode, only status, citations, and notifications work reliably.
        # Replace events may break, so we fall back to simpler behavior.
        mode = "default"
        if __metadata__:
            mode = __metadata__.get("params", {}).get("function_calling", "default")
        is_native_mode = mode == "native"

        # --- Helper Functions ---
        async def emit_status(description: str, done: bool):
            if __event_emitter__ and valves.emit_status_events:
                await __event_emitter__(
                    {
                        "type": "status",
                        "data": {"description": description, "done": done},
                    }
                )

        async def emit_notification(content: str, notification_type: str = "danger"):
            if __event_emitter__:
                await __event_emitter__(
                    {
                        "type": "notification",
                        "data": {"type": notification_type, "content": content},
                    }
                )

        async def emit_replace(content: str):
            # In native mode, replace events may not work reliably
            if __event_emitter__ and not is_native_mode:
                await __event_emitter__(
                    {
                        "type": "replace",
                        "data": {"content": content},
                    }
                )

        async def emit_message(content: str):
            if __event_emitter__ and not is_native_mode:
                await __event_emitter__(
                    {
                        "type": "message",
                        "data": {"content": content},
                    }
                )

        # --- Initialization ---
        await emit_status(f"Generating {image_count} Image(s)...", False)

        messages = body.get("messages", [])
        original_content = ""
        prompt_text = ""

        # Flag to track if we've already shown a "Backend Down" error to avoid spam
        backend_error_shown = False

        try:
            if messages:
                original_content = messages[-1]["content"]
                lines = original_content.split("\n")
                # Strip old images to clean up the prompt
                clean_lines = [
                    line
                    for line in lines
                    if not line.strip().startswith("![Generated Image")
                ]
                prompt_text = "\n".join(clean_lines).strip()
                prompt = prompt_text
            else:
                prompt = "Generate an image"
                prompt_text = prompt

            if __request__ and __user__:
                if isinstance(__user__, dict):
                    user_obj = UserModel(**__user__)
                else:
                    user_obj = __user__

                # Validate image size
                image_size = valves.image_size
                if not validate_image_size(image_size):
                    await emit_notification(
                        f"Invalid image size format: '{image_size}'. Expected format: WxH (e.g., 512x512)"
                    )
                    await emit_status("Generation Failed", True)
                    return None

                steps_to_use = image_steps
                if image_count > 1 and bulk_image_steps > 0:
                    steps_to_use = bulk_image_steps

                # Apply prompt enhancement if enabled and setting is on
                # Use UserValve if set, otherwise default to True
                should_enhance = getattr(
                    valves, "respect_image_prompt_generation", True
                )
                final_prompt = prompt
                if should_enhance:
                    final_prompt = await enhance_prompt(
                        __request__, prompt, user_obj, __model__
                    )

                images = []

                # --- Loop for Generation ---
                for i in range(image_count):

                    # 1. Update Inline Status
                    if valves.enable_inline_progress:
                        status_msg = f"\n\n> *Generating Image {i+1}/{image_count}...*"

                        current_imgs_md = ""
                        if images and valves.emit_images_incrementally:
                            current_imgs_md = "\n".join(
                                [f"![Generated Image]({img['url']})" for img in images]
                            )

                        # Determine Layout
                        if valves.replace_response:
                            if valves.display_images_above_text:
                                display_content = (
                                    f"{current_imgs_md}{status_msg}\n\n{prompt_text}"
                                )
                            else:
                                display_content = (
                                    f"{prompt_text}\n\n{current_imgs_md}{status_msg}"
                                )
                        else:
                            if valves.display_images_above_text:
                                display_content = f"{current_imgs_md}{status_msg}\n\n{original_content}"
                            else:
                                display_content = f"{original_content}\n\n{current_imgs_md}{status_msg}"

                        await emit_replace(display_content.strip())

                    try:
                        # Construct form. Note: 'steps' support depends on the backend.
                        single_image_form = CreateImageForm(
                            prompt=final_prompt,
                            n=1,
                            size=image_size,
                            steps=steps_to_use,
                        )

                        res = await image_generations(
                            request=__request__,
                            form_data=single_image_form,
                            user=user_obj,
                        )

                        if isinstance(res, list):
                            images.extend(res)

                            # 2. Emit Incremental Result
                            if valves.emit_images_incrementally:
                                imgs_md_str = "\n".join(
                                    [
                                        f"![Generated Image]({img['url']})"
                                        for img in images
                                    ]
                                )

                                if valves.replace_response:
                                    if valves.display_images_above_text:
                                        full_content = f"{imgs_md_str}\n\n{prompt_text}"
                                    else:
                                        full_content = f"{prompt_text}\n\n{imgs_md_str}"
                                    await emit_replace(full_content)
                                elif valves.display_images_above_text:
                                    full_content = (
                                        f"{imgs_md_str}\n\n{original_content}"
                                    )
                                    await emit_replace(full_content)
                                else:
                                    if valves.enable_inline_progress:
                                        full_content = (
                                            f"{original_content}\n\n{imgs_md_str}"
                                        )
                                        await emit_replace(full_content)
                                    else:
                                        for image in res:
                                            await emit_message(
                                                f"![Generated Image]({image['url']})"
                                            )

                            await emit_status(
                                f"Generated {len(images)}/{image_count} Image(s)...",
                                False,
                            )

                    except Exception as inner_e:
                        err_str = str(inner_e)
                        print(f"Generation {i+1} failed: {err_str}")

                        # 3. Intelligent Error Handling
                        # Open WebUI often throws "NoneType object is not subscriptable" if the backend is down/unconfigured
                        is_backend_issue = any(
                            x in err_str
                            for x in [
                                "Connection refused",
                                "NewConnectionError",
                                "404",
                                "NoneType",
                                "Cannot connect",
                            ]
                        )

                        if is_backend_issue:
                            await emit_notification(
                                "Image Generation Failed: Backend not running or misconfigured. Check Settings > Images."
                            )
                            backend_error_shown = True
                            break  # Stop the loop immediately
                        else:
                            await emit_notification(
                                f"Failed to generate image {i+1}: {err_str}"
                            )

                # --- Final Check ---
                if not images and image_count > 0:
                    # Only raise generic exception if we haven't already shown a specific backend error
                    if not backend_error_shown:
                        raise Exception("No images were generated.")
                    else:
                        # If backend was down, we already notified; just cleanup text.
                        pass

                # --- Cleanup "Generating..." Text ---
                imgs_md_str = "\n".join(
                    [f"![Generated Image]({image['url']})" for image in images]
                )

                if valves.replace_response:
                    if valves.display_images_above_text:
                        final_content = f"{imgs_md_str}\n\n{prompt_text}"
                    else:
                        final_content = f"{prompt_text}\n\n{imgs_md_str}"
                    await emit_replace(final_content.strip())

                elif valves.display_images_above_text:
                    final_content = f"{imgs_md_str}\n\n{original_content}"
                    await emit_replace(final_content.strip())

                else:
                    if valves.enable_inline_progress:
                        # This clears the "Generating..." line
                        final_content = f"{original_content}\n\n{imgs_md_str}"
                        await emit_replace(final_content.strip())
                    elif not valves.emit_images_incrementally and images:
                        # Fallback for non-incremental, non-inline mode
                        await emit_message(imgs_md_str)

                await emit_status(f"Generated {len(images)} Image(s)", True)

        except Exception as e:
            # Catch-all for other errors
            err_msg = str(e)
            if not backend_error_shown:
                await emit_notification(f"Action Error: {err_msg}")

            await emit_status("Generation Failed", True)
            print(f"Error generating image: {e}")

            # Restore original text if possible so user isn't stuck with "Generating..."
            if valves.enable_inline_progress and original_content:
                await emit_replace(original_content)

        return None
