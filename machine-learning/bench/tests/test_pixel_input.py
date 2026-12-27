import torch

from nsfwbench.config import MEAN, STD
from nsfwbench.convert import PixelInput


def test_each_channel_is_normalised_with_its_own_statistics():
    pixels = torch.tensor([255.0, 0.0, 51.0]).reshape(1, 3, 1, 1)

    tensor = PixelInput(torch.nn.Identity())(pixels).flatten()

    expected = [(value - mean) / std for value, mean, std in zip((1.0, 0.0, 0.2), MEAN, STD)]
    torch.testing.assert_close(tensor, torch.tensor(expected))
