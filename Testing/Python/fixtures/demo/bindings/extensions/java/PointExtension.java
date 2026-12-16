package xsb_demo;

/** Adds methods to the generated Point. */
interface PointExtension {
    default double[] toArray() {
        Point self = (Point) this;
        return new double[] {self.x(), self.y()};
    }
}
