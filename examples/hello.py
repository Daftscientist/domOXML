"""Four-line deck: HTML in, an editable PowerPoint out."""

from domoxml import Deck, Slide

deck = Deck()
deck += Slide("<h1>Hello, PowerPoint</h1>", notes="Say the title, then pause.")
deck.save("hello.pptx")
