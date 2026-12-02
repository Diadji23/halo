"""List the modules a LoRA target regex selects on Ministral 3, with no weights loaded (meta device).

Usage (in the Halo image): python check_lora_targets.py <model> '<regex>'
Uses PEFT's own matcher, so the selection is the one get_peft_model applies.
"""

import sys
from collections import Counter

import torch
from peft import LoraConfig
from peft.tuners.tuners_utils import check_target_module_exists
from transformers import AutoConfig, AutoModelForImageTextToText


def main(model: str, regex: str) -> int:
    config = AutoConfig.from_pretrained(model)
    with torch.device("meta"):
        net = AutoModelForImageTextToText.from_config(config)
    print(f"class: {type(net).__name__}  params (meta): {sum(p.numel() for p in net.parameters()) / 1e9:.2f}B")
    lora = LoraConfig(target_modules=regex)
    linear = [(n, m) for n, m in net.named_modules() if isinstance(m, torch.nn.Linear)]
    hits = [n for n, _ in linear if check_target_module_exists(lora, n)]
    vision_words = ("vision_tower", "multi_modal_projector", "patch", "pixtral")
    vision_hits = [n for n in hits if any(w in n for w in vision_words)]
    roots = Counter(n.split(".layers.")[0] for n, _ in linear)
    print("Linear modules per subtree:", dict(roots))
    print(f"selected: {len(hits)}  of which vision/projector: {len(vision_hits)}")
    print("per suffix:", dict(Counter(n.rsplit(".", 2)[-2] + "." + n.rsplit(".", 1)[-1] for n in hits)))
    print("first/last:", hits[:2], hits[-2:])
    n_layers = config.text_config.num_hidden_layers
    expected = 7 * n_layers
    print(f"text layers: {n_layers}  expected 7 x {n_layers} = {expected}")
    name_list = LoraConfig(target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"])
    list_hits = [n for n, _ in linear if check_target_module_exists(name_list, n)]
    print(f"for comparison, the plain name list selects {len(list_hits)} ({len(list_hits) - len(hits)} more, "
          f"vision among them: {sum(any(w in n for w in vision_words) for n in list_hits)})")
    return 0 if (not vision_hits and len(hits) == expected) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
