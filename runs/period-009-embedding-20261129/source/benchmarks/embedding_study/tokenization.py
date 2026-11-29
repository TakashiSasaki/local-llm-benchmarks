"""Apply a shared text boundary using the tokenizers of all four conditions."""
import ctypes as C
import os
import subprocess

MAX_TOKENS = 256
MODELS = ("minicpm", "gemma", "minilm", "fastembed")


class ModelParams12751(C.Structure):
    # llama_model_params from 532d67426, Windows x64. Only vocabulary is loaded.
    _fields_ = [
        ("devices", C.c_void_p), ("tensor_buft_overrides", C.c_void_p),
        ("n_gpu_layers", C.c_int32), ("split_mode", C.c_int),
        ("load_mode", C.c_int), ("lazy_mode", C.c_int), ("main_gpu", C.c_int32),
        ("tensor_split", C.c_void_p), ("progress_callback", C.c_void_p),
        ("progress_callback_user_data", C.c_void_p), ("kv_overrides", C.c_void_p),
        ("vocab_only", C.c_bool), ("check_tensors", C.c_bool), ("use_extra_bufts", C.c_bool),
        ("no_host", C.c_bool), ("no_alloc", C.c_bool), ("load_mtp", C.c_bool),
    ]


class LlamaVocabulary:
    def __init__(self, runtime):
        version = subprocess.run([str(runtime / "llama-server.exe"), "--version"],
                                 capture_output=True, check=True).stderr
        if b"commit 532d67426" not in version or C.sizeof(ModelParams12751) != 80:
            raise RuntimeError("GGUF tokenizer binding requires the b12751 Windows x64 ABI")
        self.dll_dir = os.add_dll_directory(str(runtime.resolve()))
        ggml = C.CDLL(str(runtime / "ggml.dll"))
        ggml.ggml_backend_load_all_from_path.argtypes = [C.c_char_p]
        ggml.ggml_backend_load_all_from_path(str(runtime.resolve()).encode())
        self.dll = C.CDLL(str(runtime / "llama.dll"))
        self.dll.llama_backend_init()
        self.dll.llama_model_default_params.restype = ModelParams12751
        self.dll.llama_model_load_from_file.argtypes = [C.c_char_p, ModelParams12751]
        self.dll.llama_model_load_from_file.restype = C.c_void_p
        self.dll.llama_model_free.argtypes = [C.c_void_p]
        self.dll.llama_model_get_vocab.argtypes = [C.c_void_p]
        self.dll.llama_model_get_vocab.restype = C.c_void_p
        self.dll.llama_vocab_n_tokens.argtypes = [C.c_void_p]
        self.dll.llama_vocab_n_tokens.restype = C.c_int32
        self.dll.llama_vocab_get_attr.argtypes = [C.c_void_p, C.c_int32]
        self.dll.llama_vocab_get_attr.restype = C.c_int
        self.dll.llama_tokenize.argtypes = [
            C.c_void_p, C.c_char_p, C.c_int32, C.POINTER(C.c_int32),
            C.c_int32, C.c_bool, C.c_bool,
        ]
        self.dll.llama_tokenize.restype = C.c_int32
        self.models = []

    def tokenizer(self, path):
        params = self.dll.llama_model_default_params()
        params.vocab_only = True
        params.n_gpu_layers = 0
        model = self.dll.llama_model_load_from_file(str(path.resolve()).encode(), params)
        if not model:
            raise RuntimeError(f"Vocabulary load failed for {path.name}")
        self.models.append(model)
        vocab = self.dll.llama_model_get_vocab(model)
        unk = next((n for n in range(self.dll.llama_vocab_n_tokens(vocab))
                    if self.dll.llama_vocab_get_attr(vocab, n) & 1), None)
        buf = (C.c_int32 * 512)()

        def tokenize(text):
            content = text.encode("utf-8")
            bounded = buf
            n = self.dll.llama_tokenize(vocab, content, len(content), bounded, len(bounded), True, True)
            if n < 0:
                bounded = (C.c_int32 * -n)()
                n = self.dll.llama_tokenize(vocab, content, len(content), bounded, len(bounded), True, True)
            if n < 0:
                raise ValueError("llama_tokenize failed to fit its output buffer")
            return bounded[:n]

        return tokenize, unk

    def close(self):
        for model in self.models:
            self.dll.llama_model_free(model)
        self.dll.llama_backend_free()
        self.dll_dir.close()


def wordpiece(path):
    from tokenizers import Tokenizer

    tokenizer = Tokenizer.from_file(str(path / "tokenizer.json"))
    tokenizer.no_padding()
    tokenizer.no_truncation()
    return lambda text: tokenizer.encode(text.strip(), add_special_tokens=True).ids, tokenizer.token_to_id("[UNK]")


def render(model, role, title, text):
    if model == "gemma":
        if role == "query":
            return f"task: question answering | query: {text}"
        if role == "sts":
            return f"task: sentence similarity | query: {text}"
        return f"title: {title or 'none'} | text: {text}"
    return "\n".join((title, text)) if role == "doc" and title else text


def common_input(tokenizers, role, title, text):
    """Choose a common prefix of the title/body; verify the exact final IDs."""
    title, text = title.strip(), text.strip()

    def encode(t, b):
        rendered = {key: render(key, role, t, b) for key in MODELS}
        ids = {key: tokenizers[key][0](rendered[key]) for key in MODELS}
        return rendered, ids

    def fits(ids):
        return all(0 < len(seq) <= MAX_TOKENS for seq in ids.values())

    def prefix(value, acceptable):
        lo, hi = 0, len(value)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if acceptable(value[:mid]):
                lo = mid
            else:
                hi = mid - 1
        return value[:lo].rstrip()

    source_lengths = (len(title), len(text))
    # Limit initial tokenization work on long Wikipedia articles. The estimate
    # only chooses a search window. The final lengths are enforced with all tokenizers.
    window = min(len(text), 2048)
    rendered, ids = encode(title, text[:window])
    while window < len(text) and fits(ids):
        window = min(2 * window, len(text))
        rendered, ids = encode(title, text[:window])
    if not fits(ids):
        if not fits(encode(title, "")[1]):
            title = prefix(title, lambda part: fits(encode(part, "")[1]))
        text = prefix(text[:window], lambda part: fits(encode(title, part)[1]))
        rendered, ids = encode(title, text)
    if not fits(ids):
        raise ValueError(f"Common token budget failed for {role}")
    return {
        "title": title, "text": text, "rendered": rendered,
        "tokens": {key: len(seq) for key, seq in ids.items()},
        "unknown": {key: seq.count(tokenizers[key][1]) for key, seq in ids.items()},
        "source_title_chars": source_lengths[0], "source_text_chars": source_lengths[1],
    }
