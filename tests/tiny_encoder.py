"""A tiny randomly initialized BERT and a word-level tokenizer, saved like the pinned encoder.

Built from a transformers config, so nothing is downloaded. The tokenizer wraps a message in
<s> ... </s> as the pinned one does. Needs the `encoder` dependency group; import it only after
checking that torch is installed.
"""

from collections.abc import Sequence
from pathlib import Path

import tokenizers
import torch
import transformers

SPECIALS = ("<pad>", "<unk>", "<s>", "</s>")


def save(directory: Path, words: Sequence[str]) -> Path:
    vocabulary = {token: n for n, token in enumerate(dict.fromkeys((*SPECIALS, *words)))}
    tokenizer = tokenizers.Tokenizer(tokenizers.models.WordLevel(vocabulary, unk_token="<unk>"))
    tokenizer.pre_tokenizer = tokenizers.pre_tokenizers.Whitespace()
    tokenizer.post_processor = tokenizers.processors.TemplateProcessing(
        single="<s> $A </s>",
        special_tokens=[("<s>", vocabulary["<s>"]), ("</s>", vocabulary["</s>"])],
    )
    transformers.PreTrainedTokenizerFast(
        tokenizer_object=tokenizer,
        pad_token="<pad>",
        unk_token="<unk>",
        cls_token="<s>",
        sep_token="</s>",
    ).save_pretrained(directory)
    torch.manual_seed(0)
    config = transformers.BertConfig(
        vocab_size=len(vocabulary),
        hidden_size=32,
        num_hidden_layers=2,
        num_attention_heads=2,
        intermediate_size=64,
        max_position_embeddings=128,
        pad_token_id=vocabulary["<pad>"],
    )
    transformers.BertModel(config, add_pooling_layer=False).save_pretrained(directory)
    return directory
